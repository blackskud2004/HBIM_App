"""Trao đổi dữ liệu: JSON toàn bộ CSDL, CSV từng sổ đăng ký, đồng bộ Revit (AssetID/Mark),
hồ sơ cấu kiện (JSON + HTML in được)."""
from __future__ import annotations

import csv
import datetime as dt
import html
import json
from pathlib import Path

from .db import MetaDB, now
from .qa import asset_completeness, sha256
from .schema import BY_KEY, GOV_COLS, GOV_LABELS, TABLES


def table_order() -> list[str]:
    """Thứ tự bảng sao cho bảng được tham chiếu đứng trước (bỏ qua tự tham chiếu)."""
    deps = {t.key: {f.fk for f in t.fields if f.type == "fk" and f.fk != t.key} for t in TABLES}
    done, out = set(), []
    while len(out) < len(TABLES):
        progressed = False
        for t in TABLES:
            if t.key not in done and deps[t.key] <= done:
                done.add(t.key)
                out.append(t.key)
                progressed = True
        if not progressed:      # vòng phụ thuộc qua khoá ngoại không bắt buộc
            rest = [t.key for t in TABLES if t.key not in done]
            out += rest
            done |= set(rest)
    return out


def _sorted_assets(rows):
    """Cấu kiện cha trước cấu kiện con."""
    by = {r["AssetID"]: r for r in rows}
    depth = {}

    def d(a, guard=0):
        if a not in depth:
            p = by.get(a, {}).get("ParentID")
            depth[a] = 0 if not p or p not in by or guard > 50 else d(p, guard + 1) + 1
        return depth[a]
    return sorted(rows, key=lambda r: d(r["AssetID"]))


# ── JSON toàn bộ ─────────────────────────────────────────────────────────────────────────────
def export_json(db: MetaDB, path: str | Path, with_log=True):
    data = {"format": "HBIM-Metadata", "schema_version": db.info("schema_version"), "exported_at": now(),
            "exported_by": db.user, "tables": {k: db.rows(k) for k in table_order()}}
    if with_log:
        data["change_log"] = db.history(limit=10 ** 9)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return sum(len(v) for v in data["tables"].values())


def upsert(db: MetaDB, table: str, rec: dict) -> str:
    t = BY_KEY[table]
    rec = {k: v for k, v in rec.items() if k in t.cols}
    rid = rec.get(t.pk)
    if rid and db.get(table, rid):
        db.update(table, rid, rec)
        return "update"
    db.insert(table, rec)
    return "insert"


def import_json(db: MetaDB, path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != "HBIM-Metadata":
        raise ValueError("Không phải tệp xuất của HBIM Metadata")
    stat = {"insert": 0, "update": 0}
    with db.tx():
        for key in table_order():
            rows = data["tables"].get(key, [])
            if key == "asset":
                rows = _sorted_assets(rows)
            for r in rows:
                stat[upsert(db, key, r)] += 1
    return stat


# ── CSV ──────────────────────────────────────────────────────────────────────────────────────
def export_csv(db: MetaDB, table: str, path: str | Path, rows=None):
    t = BY_KEY[table]
    rows = db.rows(table) if rows is None else rows
    cols = t.cols + (GOV_COLS if t.gov else [])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:      # BOM để Excel đọc đúng tiếng Việt
        w = csv.writer(f)
        w.writerow(cols)
        w.writerow([t.f(c).label if c in t.cols else GOV_LABELS[c] for c in cols])
        for r in rows:
            w.writerow(["" if r.get(c) is None else r.get(c) for c in cols])
    return len(rows)


def export_csv_all(db: MetaDB, folder: str | Path) -> int:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    n = 0
    for i, key in enumerate(table_order(), 1):
        n += export_csv(db, key, folder / f"{i:02d}_{key}.csv")
    return n


def import_csv(db: MetaDB, table: str, path: str | Path) -> dict:
    t = BY_KEY[table]
    labels = {f.label: f.name for f in t.fields}
    stat = {"insert": 0, "update": 0}
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if rows and all((v in labels or v in GOV_LABELS.values() or not v) for k, v in rows[0].items() if k):
        rows = rows[1:]          # bỏ dòng nhãn tiếng Việt (dòng 2 của tệp xuất)
    rows = [{labels.get(k, k): v for k, v in r.items() if k} for r in rows]
    if table == "asset":
        rows = _sorted_assets(rows)
    with db.tx():
        for r in rows:
            stat[upsert(db, table, r)] += 1
    return stat


# ── Đồng bộ Revit ────────────────────────────────────────────────────────────────────────────
REVIT_COLS = ["AssetID", "Mark", "ComponentType", "TraditionalName", "ModelStatus", "Authenticity", "LOD", "LOI",
              "LOK", "Building", "Zone", "System", "Materials", "DamageCount", "MaxSeverity", "Interventions",
              "LastIntervention", "Completeness", "MetadataURI"]


def revit_rows(db: MetaDB) -> list[dict]:
    out = []
    for a in db.rows("asset"):
        aid = a["AssetID"]
        chain = dict((t, r) for t, r in db.ancestors("system", a["SystemID"]))
        mats = db.con.execute('SELECT m."MaterialName", m."Species" FROM asset_material am JOIN material m '
                              'ON m."MaterialID"=am."MaterialID" WHERE am."AssetID"=?', (aid,)).fetchall()
        dmg = db.rows("damage", '"AssetID"=?', (aid,))
        ints = db.con.execute('SELECT i."InterventionID", i."EndDate", i."StartDate" FROM intervention_asset ia JOIN '
                              'intervention i ON i."InterventionID"=ia."InterventionID" WHERE ia."AssetID"=? '
                              'ORDER BY COALESCE(i."EndDate", i."StartDate")', (aid,)).fetchall()
        score, _ = asset_completeness(db, a)
        out.append({
            "AssetID": aid, "Mark": aid, "ComponentType": a["ComponentType"],
            "TraditionalName": a["TraditionalName"], "ModelStatus": a["ModelStatus"],
            "Authenticity": a.get("Authenticity") or "", "LOD": a.get("LOD") or "", "LOI": a.get("LOI") or "",
            "LOK": a.get("LOK") or "",
            "Building": (chain.get("building") or {}).get("BuildingName", ""),
            "Zone": (chain.get("zone") or {}).get("ZoneName", ""),
            "System": (chain.get("system") or {}).get("Name", ""),
            "Materials": "; ".join(f"{m[0]}" + (f" ({m[1]})" if m[1] else "") for m in mats),
            "DamageCount": len(dmg),
            "MaxSeverity": max((d["Severity"] for d in dmg), default=""),
            "Interventions": "; ".join(i[0] for i in ints),
            "LastIntervention": (ints[-1][1] or ints[-1][2] or "") if ints else "",
            "Completeness": score,
            "MetadataURI": f"hbim://{db.path.stem}/asset/{aid}",
        })
    return out


def export_revit(db: MetaDB, path: str | Path) -> int:
    """CSV/JSON tham số cho Revit: Dynamo/Add-in đọc và ghi vào phần tử có Mark = AssetID."""
    rows = revit_rows(db)
    p = Path(path)
    if p.suffix.lower() == ".json":
        p.write_text(json.dumps({"format": "HBIM-Revit-Params", "exported_at": now(), "elements": rows},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        with open(p, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, REVIT_COLS)
            w.writeheader()
            w.writerows(rows)
    return len(rows)


def import_revit(db: MetaDB, path: str | Path, model_version_id: str) -> dict:
    """Nhập danh sách phần tử xuất từ Revit (CSV: ElementId, Mark | AssetID, IfcGuid, ...).
    Ghép theo Mark = AssetID, tạo/cập nhật bản ghi model_link cho phiên bản mô hình."""
    if not db.get("model_version", model_version_id):
        raise ValueError(f"Không có phiên bản mô hình “{model_version_id}”")
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    norm = lambda r, *ks: next((str(r[k]).strip() for k in r if k and k.strip().lower() in ks and r[k]), "")
    matched, unmatched = 0, []
    seen = set()
    with db.tx():
        for r in rows:
            mark = norm(r, "mark", "assetid", "hbim_assetid")
            if not mark:
                continue
            if not db.get("asset", mark):
                unmatched.append(mark)
                continue
            seen.add(mark)
            rec = {"BIMElementID": norm(r, "elementid", "id", "element id"),
                   "IfcGuid": norm(r, "ifcguid", "ifc guid", "globalid"), "Mark": mark}
            ex = db.rows("model_link", '"AssetID"=? AND "ModelVersionID"=?', (mark, model_version_id))
            if ex:
                db.update("model_link", ex[0]["ModelLinkID"], rec)
            else:
                db.link("model_link", mark, model_version_id, rec)
            matched += 1
    missing = [a["AssetID"] for a in db.rows("asset") if a["AssetID"] not in seen]
    return {"matched": matched, "unmatched_marks": unmatched, "assets_not_in_model": missing}


# ── Hồ sơ cấu kiện ───────────────────────────────────────────────────────────────────────────
def dossier(db: MetaDB, asset_id: str) -> dict:
    a = db.get("asset", asset_id)
    if not a:
        raise KeyError(asset_id)
    score, missing = asset_completeness(db, a)
    rel = db.related("asset", asset_id)

    def plain(rows):
        return [{k: v for k, v in r.items() if not k.startswith("_")} | (
            {"_linked": r["_other"]} if "_other" in r else {}) for r in rows]
    return {
        "asset": a,
        "hierarchy": [{"level": BY_KEY[t].label, "id": r[BY_KEY[t].pk], "title": db.title(t, r)}
                      for t, r in db.ancestors("asset", asset_id)],
        "completeness": {"score": score, "missing": missing},
        "related": {BY_KEY[k].label: plain(v) for k, v in rel.items()},
        "relations_as_target": plain(db.rows("component_relation", '"TargetAssetID"=?', (asset_id,))),
        "history": db.history("asset", asset_id),
        "generated_at": now(),
    }


def dossier_html(db: MetaDB, asset_id: str) -> str:
    d = dossier(db, asset_id)
    a = d["asset"]
    t = BY_KEY["asset"]
    e = html.escape

    def table(rows, cols=None, labels=None):
        if not rows:
            return "<p class='muted'>— chưa có —</p>"
        cols = cols or [c for c in rows[0] if not c.startswith("_") and c not in GOV_COLS]
        h = "<table><tr>" + "".join(f"<th>{e(labels.get(c, c) if labels else c)}</th>" for c in cols) + "</tr>"
        for r in rows:
            h += "<tr>" + "".join(f"<td>{e(str(r.get(c) if r.get(c) is not None else ''))}</td>" for c in cols) + "</tr>"
        return h + "</table>"

    parts = [f"<h1>Hồ sơ cấu kiện {e(a['AssetID'])}</h1>",
             f"<p class='crumb'>{' › '.join(e(h['title']) for h in d['hierarchy'])}</p>",
             f"<p><b>Độ đầy đủ thông tin: {d['completeness']['score']:.0f}%</b>"
             + (f" — còn thiếu: {e(', '.join(d['completeness']['missing']))}" if d['completeness']['missing'] else "")
             + "</p><h2>Thông tin cấu kiện</h2><table>"]
    for f in t.fields:
        if a.get(f.name) not in (None, ""):
            parts.append(f"<tr><th style='width:30%'>{e(f.label)}</th><td>{e(str(a[f.name]))}</td></tr>")
    parts.append("</table>")
    rel = db.related("asset", asset_id)
    for key, rows in rel.items():
        bt = BY_KEY[key]
        parts.append(f"<h2>{e(bt.label)} ({len(rows)})</h2>")
        if rows and "_other" in rows[0]:
            lt = BY_KEY[rows[0]["_link"]]
            extra = [f.name for f in lt.fields if f.type != "fk" and f.name != lt.pk]
            flat = [{**r["_other"], **{x: r.get(x) for x in extra}} for r in rows]
            cols = [f.name for f in bt.fields if f.type not in ("longtext",)][:7] + extra
            labels = {f.name: f.label for f in bt.fields} | {f.name: f.label for f in lt.fields}
            parts.append(table(flat, cols, labels))
        else:
            cols = [f.name for f in bt.fields if f.type != "longtext" and f.name != "AssetID"][:8]
            parts.append(table(rows, cols, {f.name: f.label for f in bt.fields}))
    if d["relations_as_target"]:
        parts.append("<h2>Là đích của quan hệ</h2>")
        rt = BY_KEY["component_relation"]
        parts.append(table(d["relations_as_target"], ["RelationID", "SourceAssetID", "RelationType", "JointName"],
                           {f.name: f.label for f in rt.fields}))
    parts.append("<h2>Lịch sử chỉnh sửa</h2>")
    parts.append(table(d["history"][:50], ["At", "User", "Action"],
                       {"At": "Thời điểm", "User": "Người", "Action": "Hành động"}))
    css = ("body{font-family:Segoe UI,Arial,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#222}"
           "h1{color:#7a2e12;margin-bottom:4px}h2{border-bottom:2px solid #c9a227;padding-bottom:3px;margin-top:26px;"
           "font-size:18px}table{border-collapse:collapse;width:100%;margin:6px 0}td,th{border:1px solid #ccc;"
           "padding:4px 7px;font-size:13px;text-align:left;vertical-align:top}th{background:#f3ead7}"
           ".crumb{color:#666}.muted{color:#999}@media print{h2{page-break-after:avoid}}")
    return (f"<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'><title>Hồ sơ {e(a['AssetID'])}</title>"
            f"<style>{css}</style></head><body>" + "\n".join(parts)
            + f"<p class='muted'>Tạo lúc {dt.datetime.now():%d/%m/%Y %H:%M} — HBIM Metadata</p></body></html>")


def register_file(db: MetaDB, path: str | Path, category="Original", **extra) -> str:
    """Đăng ký một tệp số: tự điền tên, định dạng, dung lượng, SHA-256."""
    p = Path(path)
    rec = {"FileName": p.name, "Format": p.suffix.lstrip(".").upper(), "Category": category,
           "URI": db.file_uri(p), "Size": p.stat().st_size,
           "Checksum": extra.pop("Checksum", None) or (sha256(p) if p.is_file() else None), **extra}
    return db.insert("digital_file", rec)
