"""Từ FrameParams → HBIM cơ bản trong CSDL metadata: phân cấp, cấu kiện, vật liệu, quan hệ, chứng cứ (bản vẽ
gốc), đợt số hoá, mô hình IFC + liên kết AssetID ↔ IfcGuid, hình học."""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from ..db import MetaDB
from ..exchange import register_file
from ..qa import sha256
from ..schema import BY_KEY
from .frame import DRAWN, GUESS, FrameParams, build
from .ifcwrite import write_ifc

MAT_TYPE = {"Gỗ lim": ("Gỗ", "Erythrophleum fordii"), "Gỗ mít": ("Gỗ", "Artocarpus heterophyllus"),
            "Đá xanh": ("Đá", None), "Ngói mũi hài": ("Ngói", None), "Ngói lót": ("Ngói", None),
            "Gạch – vữa": ("Vữa", None)}
SYS = {"Khung gỗ": "Hệ khung - vì kèo", "Liên kết dọc": "Hệ khung - liên kết dọc", "Hệ mái": "Hệ mái",
       "Nền móng": "Hệ nền móng", "Trang trí": "Hệ trang trí", "Tường bao": "Hệ tường bao"}


def _zone_type(name):
    if name.startswith("Chái"):
        return "Chái"
    if name == "Gian giữa":
        return "Gian giữa"
    if name in ("Hậu cung", "Ống muống"):
        return "Hậu cung"
    return "Gian bên"


def files_dir(db: MetaDB) -> Path:
    d = db.path.parent / f"{db.path.stem}_tep"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sources(source) -> list[dict]:
    """Chuẩn hoá nguồn bản vẽ: None | đường dẫn | danh sách đường dẫn | danh sách {path, role, page, used}.
    used: danh sách mục đích đã dùng (["Lưới cột", "Cao độ"]); [] = không dùng; None/thiếu = coi như đã dùng."""
    if not source:
        return []
    if isinstance(source, (str, Path)):
        return [{"path": str(source), "role": "Bản vẽ", "page": None}]
    out = []
    for it in source:
        out.append(it if isinstance(it, dict) else {"path": str(it), "role": "Bản vẽ", "page": None})
    return out


def _store_original(db: MetaDB, folder: Path, src: Path) -> str:
    """Lưu bản vẽ gốc vào thư mục tệp của CSDL và trả FileID. Không chép trùng:
    - đã có tệp số cùng SHA-256 (và tệp còn trên đĩa) → dùng lại bản ghi đó;
    - trong thư mục đã có tệp cùng tên, cùng nội dung (chưa đăng ký) → chỉ đăng ký, không chép;
    - cùng tên nhưng khác nội dung → chép với tên có dấu thời gian."""
    h = sha256(src)
    for f in db.rows("digital_file", '"Checksum"=?', (h,)):
        p = db.file_path(f["URI"])
        if p is not None and p.is_file():
            return f["FileID"]
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / src.name
    if dst.exists() and dst.resolve() != src.resolve():
        if dst.stat().st_size != src.stat().st_size or sha256(dst) != h:
            dst = dst.with_name(f"{dst.stem}_{dt.datetime.now():%Y%m%d%H%M%S%f}{dst.suffix}")
    if not dst.exists():
        shutil.copy2(src, dst)
    return register_file(db, dst, "Original", Creator=db.user, AccessLevel="Nội bộ",
                         Software="Bản vẽ 2D gốc", Checksum=h)


def _page_ranges(pages) -> str:
    """[0,1,2,5,9,10] → 'trang 1–3, 6, 10–11'."""
    ps = sorted({p for p in pages if p is not None})
    if not ps:
        return ""
    parts, a, b = [], ps[0], ps[0]
    for p in ps[1:] + [None]:
        if p is not None and p == b + 1:
            b = p
            continue
        parts.append(f"{a + 1}" if a == b else f"{a + 1}–{b + 1}")
        if p is not None:
            a = b = p
    return "trang " + ", ".join(parts)


def _evidence_groups(items) -> list[dict]:
    """Gom nguồn theo tệp: các trang đã dùng gom theo vai trò → mỗi nhóm một chứng cứ gắn với cấu kiện;
    các trang không dùng của cùng tệp → một chứng cứ tham khảo (không gắn từng cấu kiện).
    Tránh hồ sơ hàng trăm trang sinh hàng chục nghìn liên kết cấu kiện ↔ chứng cứ."""
    groups: dict = {}
    for it in items:
        used = it.get("used")
        is_used = used is None or bool(used)
        role = (it.get("role") or "Bản vẽ") if is_used else "Hồ sơ bản vẽ (tham khảo)"
        g = groups.setdefault((str(Path(it["path"]).resolve()), role), {
            "path": it["path"], "role": role, "pages": [], "used": is_used, "purpose": set()})
        g["pages"].append(it.get("page"))
        g["purpose"].update(used or [])
    return list(groups.values())


def generate_hbim(db: MetaDB, p: FrameParams, source: str | Path | None = None, site_id: str | None = None,
                  notes: list[str] | None = None, write_model=True) -> dict:
    errs = p.validate()
    if errs:
        raise ValueError("\n".join(errs))
    zones, comps = build(p)
    today = dt.date.today().isoformat()
    res = {"zones": zones}
    with db.tx():
        # ── phân cấp ──────────────────────────────────────────────────────────────────────
        if site_id:
            site = db.get("site", site_id)
            if not site:
                raise ValueError(f"Không có di tích {site_id}")
        else:
            prj = db.rows("project")
            prj_id = prj[0]["ProjectID"] if prj else db.insert("project", {
                "ProjectName": f"Số hoá HBIM {p.site_name}", "Objective": "Lập HBIM cơ bản từ bản vẽ 2D",
                "StartDate": today})
            ht = p.heritage_type if p.heritage_type in BY_KEY["site"].f("HeritageType").choices else "Khác"
            site_id = db.insert("site", {"ProjectID": prj_id, "Name": p.site_name, "HeritageType": ht})
        inner = len(p.bays) - 2 * p.n_chai
        bld = db.insert("building", {"SiteID": site_id, "BuildingName": p.building_name, "Bays": inner,
                                     "Wings": 2 * p.n_chai,
                                     "Description": f"HBIM cơ bản dựng tự động từ bản vẽ "
                                                    f"{', '.join(dict.fromkeys(Path(i['path']).name for i in _sources(source))) or '(nhập tay)'}"
                                                    f" ngày {today}"})
        zone_ids = [db.insert("zone", {"BuildingID": bld, "ZoneName": z, "ZoneType": _zone_type(z),
                                       "Level": f"{p.floor / 1000:+.3f}"}) for z in zones]
        sys_ids = {}

        def system(zi, name):
            k = (zi, name)
            if k not in sys_ids:
                sys_ids[k] = db.insert("system", {"ZoneID": zone_ids[zi], "SystemType": SYS[name], "Name": name})
            return sys_ids[k]
        mat_ids = {}

        def material(m):
            if m not in mat_ids:
                ex = db.rows("material", '"MaterialName"=?', (m,))
                if ex:
                    mat_ids[m] = ex[0]["MaterialID"]
                else:
                    t, sp = MAT_TYPE.get(m, ("Khác", None))
                    mat_ids[m] = db.insert("material", {"MaterialName": m, "MaterialType": t, "Species": sp,
                                                        "VerificationSource": "Giả định theo kiểu thức, chưa giám định"})
            return mat_ids[m]
        # ── bản vẽ gốc: tệp số + chứng cứ + đợt số hoá ────────────────────────────────────
        fdir = files_dir(db)
        ev_ids, ev_ref, copied = [], [], {}
        for it in _evidence_groups(_sources(source)):
            src = Path(it["path"])
            if not src.exists():
                continue
            key = str(src.resolve())
            if key not in copied:                       # cùng một tệp nhiều trang → một tệp số
                copied[key] = _store_original(db, fdir / "ban_ve", src)
            rng = _page_ranges(it["pages"]) if src.suffix.lower() == ".pdf" else ""
            if rng and not it["used"]:
                rng = f"{len(set(it['pages']))} trang ({rng})"
            title = f"{it['role']}: {src.name}" + (f" — {rng}" if rng else "")
            if len(title) > 250:
                title = title[:247] + "…"
            desc = (f"Dùng để dựng: {', '.join(sorted(it['purpose']))}." if it["purpose"] else "") if it["used"] else \
                "Các trang trong hồ sơ không dùng trực tiếp để dựng mô hình (chi tiết, thuyết minh, trang trùng…)."
            eid = db.insert("evidence", {
                "EvidenceType": "Bản vẽ", "Title": title, "Description": desc or None,
                "SourceName": str(src), "EvidenceDate": today, "FileID": copied[key],
                "VerificationStatus": "Chưa xác minh", "Reliability": "Trung bình", "AccessLevel": "Nội bộ"})
            (ev_ids if it["used"] else ev_ref).append(eid)
        ev_id = ev_ids[0] if ev_ids else None
        sv = db.insert("survey", {"BuildingID": bld, "SurveyDate": today, "Method": "Số hoá bản vẽ 2D",
                                  "Surveyor": db.user, "Area": "Toàn công trình",
                                  "Configuration": json.dumps(p.to_dict(), ensure_ascii=False),
                                  "QAResult": "\n".join(notes or [])[:4000]})
        # ── cấu kiện ──────────────────────────────────────────────────────────────────────
        ids = {}
        for c in comps:
            main_src = DRAWN if c.source.startswith(DRAWN) else GUESS
            rec = {"SystemID": system(c.zone, c.system), "ComponentType": c.ctype, "TraditionalName": c.name,
                   "Location": c.location, "LOD": "LOD200", "LOI": "LOI2",
                   "LOK": "LOK2" if main_src == DRAWN else "LOK1", "ModelStatus": "Existing",
                   "Authenticity": "Chưa xác định", "DataSource": main_src,
                   "Morphology": f"Nguồn: {c.source}. Dựng tự động từ bản vẽ — cần đối chiếu hiện trường."}
            for k in ("Length", "Width", "Height", "Diameter"):
                if k in c.dims:
                    rec[k] = c.dims[k]
            ids[c.key] = db.insert("asset", rec)
            db.link("asset_material", ids[c.key], material(c.material), {"Portion": "Toàn bộ (giả định)"})
            db.link("survey_asset", sv, ids[c.key], {"Observation": f"Số hoá — {c.source}"})
            for e in ev_ids:
                db.link("asset_evidence", ids[c.key], e, {"EvidenceRole": "Nguồn dựng mô hình"})
        for c in comps:
            for tgt, typ, joint in c.relations:
                if tgt in ids:
                    db.insert("component_relation", {"SourceAssetID": ids[c.key], "TargetAssetID": ids[tgt],
                                                     "RelationType": typ, "JointName": joint or None,
                                                     "Description": "Suy đoán theo kiểu thức"})
        # ── mô hình 3D ────────────────────────────────────────────────────────────────────
        if write_model:
            mdir = fdir / "mo_hinh"
            mdir.mkdir(parents=True, exist_ok=True)
            ifc_path = mdir / f"{bld}_tu_dong_R01.ifc"
            site = db.get("site", site_id)
            guids = write_ifc(ifc_path, comps, ids, zones, {"project": site["Name"], "site": site["Name"],
                                                             "building": p.building_name, "user": db.user})
            json_path = ifc_path.with_suffix(".hbim3d.json")
            json_path.write_text(json.dumps({"building": bld, "params": p.to_dict(),
                                             "evidences": list(ev_ids) + list(ev_ref), "assets": {
                ids[c.key]: {"solids": c.solids, "type": c.ctype, "name": c.name, "source": c.source, "mat": c.material,
                             "ifc": guids[c.key]} for c in comps}}, ensure_ascii=False), encoding="utf-8")
            ifc_file = register_file(db, ifc_path, "Derived", Software="HBIM Metadata – dựng tự động",
                                     Creator=db.user, Version="R01")
            register_file(db, json_path, "Derived", Software="HBIM Metadata – hình học xem 3D", Creator=db.user)
            mv = db.insert("model_version", {"Revision": f"{bld}-AUTO-R01", "CreatedDate": today, "ModelStatus": "WIP",
                                             "Software": "HBIM Metadata", "FileID": ifc_file,
                                             "Description": f"Mô hình LOD200 dựng tự động cho {p.building_name}"})
            geo = db.insert("geometry", {"GeometryType": "BIM geometry", "FileID": ifc_file,
                                         "Description": f"Mô hình IFC tự động — {p.building_name}",
                                         "CoordinateSystem": "Cục bộ (mm), X dọc nhà, Y ngang nhà, Z cao độ",
                                         "PointCount": len(comps)})
            for c in comps:
                db.link("asset_geometry", ids[c.key], geo, {"GeometryRole": "Mô hình hiện trạng"})
                db.link("model_link", ids[c.key], mv, {"IfcGuid": guids[c.key], "Mark": ids[c.key]})
            res.update(ifc=str(ifc_path), json=str(json_path), model_version=mv)
    res.update(site=site_id, building=bld, assets=len(comps), ids=ids, survey=sv, evidence=ev_id, evidences=ev_ids,
               evidences_ref=ev_ref,
               drawn=sum(1 for c in comps if c.source.startswith(DRAWN)))
    return res
