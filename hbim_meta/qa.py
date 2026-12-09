"""Kiểm tra chất lượng dữ liệu (QA/QC) cho CSDL metadata HBIM."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from .schema import BY_KEY, HIERARCHY, TABLES

ERR, WARN, INFO = "Lỗi", "Cảnh báo", "Gợi ý"


@dataclass
class Issue:
    level: str
    table: str
    rid: str
    message: str


def sha256(path: str | Path, chunk=1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def asset_completeness(db, asset: dict) -> tuple[float, list[str]]:
    """Điểm đầy đủ thông tin của một cấu kiện (0–100) và danh sách mục còn thiếu."""
    t = BY_KEY["asset"]
    core = ["ComponentType", "TraditionalName", "Location", "ModelStatus", "LOD", "LOI", "JointType",
            "Authenticity"]
    dims = ["Length", "Width", "Height", "Diameter"]
    missing = [t.f(c).label for c in core if asset.get(c) in (None, "")]
    if all(asset.get(c) in (None, "") for c in dims):
        missing.append("Kích thước")
    aid = asset["AssetID"]
    q = lambda tab, col: db.con.execute(f'SELECT COUNT(*) FROM "{tab}" WHERE "{col}"=?', (aid,)).fetchone()[0]
    links = {"Hình học": q("asset_geometry", "AssetID"), "Vật liệu": q("asset_material", "AssetID"),
             "Chứng cứ": q("asset_evidence", "AssetID"), "Khảo sát": q("survey_asset", "AssetID"),
             "Liên kết mô hình BIM": q("model_link", "AssetID")}
    missing += [k for k, v in links.items() if v == 0]
    total = len(core) + 1 + len(links)
    return round(100 * (total - len(missing)) / total, 0), missing


def run_checks(db, check_files=True) -> list[Issue]:
    out: list[Issue] = []
    # 1. Ràng buộc khoá ngoại ở mức SQLite (bản ghi mồ côi)
    for row in db.con.execute("PRAGMA foreign_key_check"):
        out.append(Issue(ERR, row[0], str(row[1]), f"Khoá ngoại trỏ tới {row[2]} không tồn tại"))
    # 2. Trường bắt buộc + danh mục
    for t in TABLES:
        for r in db.rows(t.key):
            for f in t.fields:
                v = r.get(f.name)
                if f.required and v in (None, ""):
                    out.append(Issue(ERR, t.key, r[t.pk], f"Thiếu trường bắt buộc “{f.label}”"))
                elif f.type == "choice" and v not in (None, "") and f.choices and v not in f.choices:
                    out.append(Issue(WARN, t.key, r[t.pk], f"“{f.label}” = “{v}” ngoài danh mục"))
    # 3. Quy ước mã phân cấp: mã con bắt đầu bằng mã cha
    for key in HIERARCHY[2:]:
        t = BY_KEY[key]
        for r in db.rows(key):
            parent = r.get("ParentID") if key == "asset" and r.get("ParentID") else r.get(t.hier)
            if parent and not str(r[t.pk]).startswith(str(parent)):
                out.append(Issue(INFO, key, r[t.pk], f"Mã không theo quy ước phân cấp (không bắt đầu bằng “{parent}”)"))
    # 4. Cấu kiện: độ đầy đủ, chứng cứ, hình học
    for a in db.rows("asset"):
        score, missing = asset_completeness(db, a)
        if score < 60:
            out.append(Issue(WARN, "asset", a["AssetID"], f"Độ đầy đủ {score:.0f}% — thiếu: {', '.join(missing)}"))
        elif missing:
            out.append(Issue(INFO, "asset", a["AssetID"], f"Độ đầy đủ {score:.0f}% — thiếu: {', '.join(missing)}"))
        if a.get("ModelStatus") in ("Replaced", "Restored"):
            n = db.con.execute('SELECT COUNT(*) FROM intervention_asset WHERE "AssetID"=?', (a["AssetID"],)).fetchone()[0]
            if not n:
                out.append(Issue(WARN, "asset", a["AssetID"],
                                 f"Trạng thái “{a['ModelStatus']}” nhưng không có bản ghi can thiệp nào"))
    # 5. Hư hỏng nặng chưa có can thiệp / theo dõi
    for d in db.rows("damage"):
        sev = (d.get("Severity") or "0")[0]
        if sev in "34":
            n = db.con.execute('SELECT COUNT(*) FROM intervention_asset WHERE "DamageID"=?', (d["DamageID"],)).fetchone()[0]
            if not n and d.get("Monitoring") in (None, "", "Không"):
                out.append(Issue(WARN, "damage", d["DamageID"],
                                 f"Hư hỏng mức {d['Severity']} chưa có can thiệp hay theo dõi"))
        ev = db.con.execute('SELECT COUNT(*) FROM asset_evidence WHERE "DamageID"=?', (d["DamageID"],)).fetchone()[0]
        if not ev:
            out.append(Issue(INFO, "damage", d["DamageID"], "Hư hỏng chưa có ảnh/chứng cứ đính kèm"))
        if d.get("FaceID"):
            f = db.get("component_face", d["FaceID"])
            if f and f["AssetID"] != d["AssetID"]:
                out.append(Issue(ERR, "damage", d["DamageID"], "Mặt cấu kiện không thuộc cấu kiện bị hư hỏng"))
    # 6. Can thiệp: phải có phê duyệt, ngày hợp lệ, chứng cứ trước/sau
    for i in db.rows("intervention"):
        if not i.get("ApprovalReference"):
            out.append(Issue(WARN, "intervention", i["InterventionID"], "Chưa có văn bản phê duyệt"))
        if i.get("StartDate") and i.get("EndDate") and i["EndDate"] < i["StartDate"]:
            out.append(Issue(ERR, "intervention", i["InterventionID"], "Ngày kết thúc trước ngày bắt đầu"))
        roles = {r[0] for r in db.con.execute('SELECT "EvidenceRole" FROM asset_evidence WHERE "InterventionID"=?',
                                              (i["InterventionID"],))}
        for need in ("Trước can thiệp", "Sau can thiệp"):
            if need not in roles:
                out.append(Issue(INFO, "intervention", i["InterventionID"], f"Thiếu chứng cứ “{need}”"))
        n = db.con.execute('SELECT COUNT(*) FROM intervention_asset WHERE "InterventionID"=?',
                           (i["InterventionID"],)).fetchone()[0]
        if not n:
            out.append(Issue(WARN, "intervention", i["InterventionID"], "Chưa gắn với cấu kiện nào"))
    # 7. Chứng cứ chưa xác minh / không có nguồn
    for e in db.rows("evidence"):
        if not (e.get("FileID") or e.get("ReferenceURI")):
            out.append(Issue(WARN, "evidence", e["EvidenceID"], "Không có tệp hay đường dẫn tới tư liệu"))
        if e.get("VerificationStatus") == "Mâu thuẫn":
            out.append(Issue(WARN, "evidence", e["EvidenceID"], "Chứng cứ đang mâu thuẫn, cần đối chiếu"))
    # 8. Quan hệ trùng
    seen = set()
    for r in db.rows("component_relation"):
        k = (r["SourceAssetID"], r["TargetAssetID"], r["RelationType"])
        if k in seen:
            out.append(Issue(WARN, "component_relation", r["RelationID"], "Quan hệ trùng lặp"))
        seen.add(k)
    # 9. Tệp số: tồn tại, checksum
    if check_files:
        for tab in ("digital_file", "file_version"):
            pk = BY_KEY[tab].pk
            for f in db.rows(tab):
                uri = f.get("URI")
                if not uri:
                    if tab == "digital_file":
                        out.append(Issue(WARN, tab, f[pk], "Chưa có đường dẫn tệp"))
                    continue
                p = db.file_path(uri)
                if not p.exists():
                    out.append(Issue(ERR, tab, f[pk], f"Không tìm thấy tệp: {uri}"))
                elif not f.get("Checksum"):
                    out.append(Issue(INFO, tab, f[pk], "Chưa có checksum SHA-256"))
                elif p.is_file() and sha256(p) != f["Checksum"]:
                    out.append(Issue(ERR, tab, f[pk], "Checksum không khớp — tệp đã bị thay đổi hoặc hỏng"))
    order = {ERR: 0, WARN: 1, INFO: 2}
    out.sort(key=lambda i: (order[i.level], i.table, i.rid))
    return out
