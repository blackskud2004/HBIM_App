"""Dữ liệu mẫu minh hoạ: 'Đình làng Mẫu' (giả lập, không phải di tích có thật).
Tạo đủ 13 nhóm metadata và các liên kết N:M để thử mọi chức năng."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

from .db import MetaDB
from .exchange import register_file


def _png(path: Path, rgb, w=96, h=64):
    """PNG một màu tối giản (ảnh giữ chỗ cho tư liệu mẫu)."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def build_sample(db: MetaDB, files_dir: str | Path | None = None) -> dict:
    files_dir = Path(files_dir or db.path.parent / (db.path.stem + "_tep"))
    files_dir.mkdir(parents=True, exist_ok=True)
    ids = {}
    with db.tx():
        prj = db.insert("project", {
            "ProjectName": "Số hoá HBIM Đình làng Mẫu", "Objective": "Lập hồ sơ HBIM phục vụ bảo tồn, tu bổ",
            "Scope": "Toà đại đình 3 gian 2 chái, hậu cung; hệ khung gỗ, mái, nền", "EIR": "EIR-DLM-01 (giả lập)",
            "BEP": "BEP-DLM-01 (giả lập)", "Standards": "ISO 19650; IFC 4; Luật Di sản văn hoá",
            "Organization": "Đơn vị tư vấn mẫu", "StartDate": "2026-03-01", "EndDate": "2026-12-31"})
        site = db.insert("site", {
            "ProjectID": prj, "Name": "Đình làng Mẫu", "HeritageType": "Đình", "Province": "Hà Nội",
            "Address": "Xã Mẫu, Hà Nội (giả lập)", "Latitude": 21.0285, "Longitude": 105.8048,
            "Period": "Thế kỷ XVII, trùng tu thời Nguyễn", "LegalStatus": "Di tích cấp tỉnh",
            "Origin": "Dữ liệu minh hoạ, không phải di tích có thật",
            "CulturalValue": "Kiến trúc gỗ chạm khắc, tín ngưỡng thờ Thành hoàng"})
        dd = db.insert("building", {"SiteID": site, "BuildingName": "Đại đình", "Function": "Tế lễ, hội họp",
                                    "Orientation": "Nam", "Bays": 3, "Wings": 2, "Period": "Thế kỷ XVII"})
        hc = db.insert("building", {"SiteID": site, "BuildingName": "Hậu cung", "Function": "Thờ Thành hoàng",
                                    "Orientation": "Nam", "Bays": 1})
        gg = db.insert("zone", {"BuildingID": dd, "ZoneName": "Gian giữa", "ZoneType": "Gian giữa", "Level": "±0.000"})
        gt = db.insert("zone", {"BuildingID": dd, "ZoneName": "Gian trái", "ZoneType": "Gian bên"})
        mai = db.insert("zone", {"BuildingID": dd, "ZoneName": "Mái", "ZoneType": "Tầng mái"})
        db.insert("zone", {"BuildingID": hc, "ZoneName": "Gian thờ", "ZoneType": "Hậu cung"})
        kg = db.insert("system", {"ZoneID": gg, "SystemType": "Hệ khung - vì kèo", "Name": "Khung gỗ"})
        nm = db.insert("system", {"ZoneID": gg, "SystemType": "Hệ nền móng", "Name": "Nền móng"})
        kg2 = db.insert("system", {"ZoneID": gt, "SystemType": "Hệ khung - vì kèo", "Name": "Khung gỗ"})
        hm = db.insert("system", {"ZoneID": mai, "SystemType": "Hệ mái", "Name": "Hệ mái"})

        # vật liệu
        lim = db.insert("material", {"MaterialName": "Gỗ lim", "MaterialType": "Gỗ", "Species": "Erythrophleum fordii",
                                     "MaterialOrigin": "Nghệ An (theo tư liệu)", "SurfaceFinish": "Để mộc",
                                     "Properties": "Gỗ nhóm II, chịu lực tốt, chống mối khá",
                                     "VerificationSource": "Giám định mẫu gỗ (giả lập)"})
        mit = db.insert("material", {"MaterialName": "Gỗ mít", "MaterialType": "Gỗ", "Species": "Artocarpus heterophyllus",
                                     "SurfaceFinish": "Sơn son thếp vàng"})
        da = db.insert("material", {"MaterialName": "Đá xanh", "MaterialType": "Đá", "MaterialOrigin": "Thanh Hoá"})
        ngoi = db.insert("material", {"MaterialName": "Ngói mũi hài", "MaterialType": "Ngói"})

        # cấu kiện
        A = {}

        def asset(key, sys, ctype, name, mat, **kw):
            rec = {"SystemID": sys, "ComponentType": ctype, "TraditionalName": name, "ModelStatus": "Existing",
                   "LOD": "LOD300", "LOI": "LOI3", "Authenticity": "Nguyên gốc", **kw}
            A[key] = db.insert("asset", rec)
            if mat:
                db.link("asset_material", A[key], mat, {"Portion": "Toàn bộ"})
            return A[key]
        for i, (loc, st) in enumerate([("Trục A-2", "Existing"), ("Trục A-3", "Restored"),
                                       ("Trục B-2", "Existing"), ("Trục B-3", "Existing")], 1):
            asset(f"C{i}", kg, "Cột cái", f"Cột cái C{i}", lim, Location=loc, Diameter=420, Height=6200,
                  JointType="Mộng xuyên, chân cột kê đá tảng", Workmanship="Đẽo tay, bào soi",
                  ModelStatus=st, Authenticity="Nguyên gốc có sửa chữa" if st == "Restored" else "Nguyên gốc")
        asset("CD1", kg, "Câu đầu", "Câu đầu vì V2", lim, Location="Vì V2", Length=3600, Width=280, Height=360,
              JointType="Mộng ngõng đầu cột")
        asset("CD2", kg, "Câu đầu", "Câu đầu vì V3", lim, Location="Vì V3", Length=3600, Width=280, Height=360)
        asset("XN", kg, "Xà nách", "Xà nách trục A", lim, Location="Trục A", Length=2400)
        asset("K1", kg, "Kèo", "Kèo vì V2", lim, Location="Vì V2", Length=5200, LOD="LOD350")
        asset("TL", kg, "Thượng lương", "Thượng lương", mit, Location="Nóc gian giữa", Length=3900)
        for j in (1, 2):
            A[f"D{j}"] = db.insert("asset", {"SystemID": kg, "ParentID": A["CD1"], "ComponentType": "Đấu",
                                             "TraditionalName": f"Đấu kê con chồng {j}", "ModelStatus": "Existing",
                                             "LOD": "LOD300"})
        asset("DT2", nm, "Đá tảng", "Đá tảng chân cột C2", da, Location="Trục A-3", Width=700, Length=700)
        asset("C5", kg2, "Cột quân", "Cột quân trục A-1", lim, Location="Trục A-1", Diameter=320, Height=4300)
        asset("NG", hm, "Ngói", "Mái ngói gian giữa", ngoi, ModelStatus="Replaced", Authenticity="Thay thế", LOD="LOD200")
        ids["assets"] = A

        # mặt cấu kiện
        fa = db.insert("component_face", {"AssetID": A["C2"], "FaceName": "Mặt Nam (phía sân)", "Orientation": "Nam"})
        db.insert("component_face", {"AssetID": A["C2"], "FaceName": "Mặt Bắc", "Orientation": "Bắc"})

        # tệp số + khảo sát + hình học
        f_scan = files_dir / "KS01_tong_the.e57.txt"
        f_scan.write_text("Tệp giữ chỗ cho mây điểm quét laser (minh hoạ)\n", encoding="utf-8")
        F = {"scan": register_file(db, f_scan, "Original", Software="Leica Cyclone", Creator="Tổ khảo sát",
                                   AccessLevel="Nội bộ", BackupLocation="NAS/HBIM/DLM01")}
        for k, color in (("c2_truoc", (120, 85, 60)), ("c2_sau", (150, 110, 70)), ("k1_muc", (90, 70, 50)),
                         ("toan_canh", (180, 160, 120))):
            p = files_dir / f"anh_{k}.png"
            _png(p, color)
            F[k] = register_file(db, p, "Original", Software="Máy ảnh", AccessLevel="Nội bộ")
        p = files_dir / "mo_hinh_DLM01_R02.ifc.txt"
        p.write_text("Tệp giữ chỗ mô hình IFC (minh hoạ)\n", encoding="utf-8")
        F["ifc"] = register_file(db, p, "Derived", Software="Revit 2026")
        db.insert("file_version", {"FileID": F["ifc"], "Revision": "R01", "CreatedDate": "2026-05-10",
                                   "Note": "Mô hình hiện trạng ban đầu"})
        db.insert("file_version", {"FileID": F["ifc"], "Revision": "R02", "CreatedDate": "2026-09-02",
                                   "Note": "Cập nhật sau khảo sát bổ sung"})
        ids["files"] = F

        s1 = db.insert("survey", {"BuildingID": dd, "SurveyDate": "2026-03-12", "Method": "Quét laser mặt đất (TLS)",
                                  "Equipment": "Leica RTC360", "Surveyor": "Nguyễn Văn A", "Area": "Toàn bộ đại đình",
                                  "Coverage": 96, "ControlPoints": "6 điểm khống chế, VN-2000 KTT 105°",
                                  "CoordinateSystem": "VN-2000 / KTT 105° múi 3°", "Accuracy": 3,
                                  "QAResult": "Sai số đăng ký trạm 2,1 mm"})
        s2 = db.insert("survey", {"BuildingID": dd, "SurveyDate": "2026-03-13",
                                  "Method": "Chụp ảnh đo (Photogrammetry)", "Equipment": "Sony A7R IV",
                                  "Surveyor": "Trần Thị B", "Area": "Cột, câu đầu gian giữa", "Accuracy": 5})
        s3 = db.insert("survey", {"BuildingID": dd, "SurveyDate": "2026-03-14", "Method": "Khảo sát hiện trạng",
                                  "Surveyor": "Lê Văn C", "Area": "Hệ khung gian giữa"})
        g_pc = db.insert("geometry", {"GeometryType": "Point cloud", "Description": "Mây điểm tổng thể KS01",
                                      "SurveyID": s1, "FileID": F["scan"], "CoordinateSystem": "VN-2000",
                                      "Accuracy": 3, "PointCount": 25_400_000})
        g_bim = db.insert("geometry", {"GeometryType": "BIM geometry", "Description": "Mô hình Revit R02",
                                       "FileID": F["ifc"], "Accuracy": 10})
        g_mesh = db.insert("geometry", {"GeometryType": "Mesh", "Description": "Lưới có texture cột C2",
                                        "SurveyID": s2, "Accuracy": 5, "PointCount": 820_000})
        for k in ("C1", "C2", "C3", "C4", "CD1", "CD2", "XN", "K1", "TL", "DT2"):
            db.link("asset_geometry", A[k], g_pc, {"GeometryRole": "Dữ liệu đo gốc"})
            db.link("asset_geometry", A[k], g_bim, {"GeometryRole": "Mô hình hiện trạng"})
            db.link("survey_asset", s1, A[k], {"Observation": "Đã quét đủ"})
        db.link("asset_geometry", A["C2"], g_mesh, {"GeometryRole": "Dữ liệu đo gốc"})
        db.link("survey_asset", s2, A["C2"], {"Observation": "Chụp 48 ảnh quanh cột"})
        db.link("survey_asset", s3, A["C2"], {"Observation": "Chân cột mặt Nam bị mối, gõ nghe rỗng"})
        db.link("survey_asset", s3, A["K1"], {"Observation": "Đầu kèo mục do dột"})

        # hư hỏng
        d1 = db.insert("damage", {"AssetID": A["C2"], "FaceID": fa, "DamageType": "Mối mọt", "Location": "Chân cột, mặt Nam",
                                  "Extent": "Cao 0–600 mm, ~30% chu vi", "Dimensions": "600 × 400 mm",
                                  "Severity": "3 - Nặng", "Cause": "Ẩm chân cột, nền thấp hơn sân",
                                  "ObservationDate": "2026-03-14", "Assessor": "Lê Văn C",
                                  "Monitoring": "Theo dõi định kỳ"})
        d2 = db.insert("damage", {"AssetID": A["CD1"], "DamageType": "Nứt", "Location": "Giữa nhịp", "Dimensions": "dài 900 mm",
                                  "Severity": "2 - Trung bình", "Cause": "Co ngót tự nhiên", "ObservationDate": "2026-03-14"})
        d3 = db.insert("damage", {"AssetID": A["K1"], "DamageType": "Mục", "Location": "Đầu kèo phía hiên",
                                  "Severity": "4 - Nguy hiểm", "Cause": "Dột mái kéo dài", "ObservationDate": "2026-03-14",
                                  "Monitoring": "Không"})
        db.insert("damage", {"AssetID": A["C2"], "DamageType": "Nghiêng", "Location": "Toàn thân cột",
                             "Dimensions": "lệch 13 mm / 6,2 m", "Severity": "2 - Trung bình",
                             "ObservationDate": "2026-03-20", "Assessor": "Phân tích C2M từ mây điểm"})
        ids["damage"] = [d1, d2, d3]

        # phiên bản mô hình
        m1 = db.insert("model_version", {"ModelVersionID": "BIM-REV-01", "Revision": "R01", "CreatedDate": "2026-05-10",
                                         "ModelStatus": "Archived", "Software": "Revit 2026", "FileID": F["ifc"]})
        m2 = db.insert("model_version", {"ModelVersionID": "BIM-REV-02", "Revision": "R02", "CreatedDate": "2026-09-02",
                                         "ModelStatus": "Published", "Software": "Revit 2026", "FileID": F["ifc"]})
        for n, k in enumerate(("C1", "C2", "C3", "C4", "CD1", "CD2", "XN", "K1", "TL", "DT2", "C5"), 1):
            db.link("model_link", A[k], m2, {"BIMElementID": str(412000 + n), "Mark": A[k]})
            if k != "C5":
                db.link("model_link", A[k], m1, {"BIMElementID": str(311000 + n), "Mark": A[k]})

        # can thiệp
        i1 = db.insert("intervention", {"InterventionID": "INT-2018-001", "InterventionType": "Tu bổ",
                                        "Title": "Bổ chân cột C2 bằng gỗ lim mới", "StartDate": "2018-10-01",
                                        "EndDate": "2018-11-15", "StateBefore": "Chân cột mục 400 mm",
                                        "WorkDuring": "Cắt bỏ phần mục, nối mộng rồng gỗ lim", "StateAfter": "Ổn định",
                                        "Materials": "Gỗ lim", "Technique": "Nối mộng rồng, chốt gỗ",
                                        "Contractor": "Đơn vị thi công mẫu", "ApprovalReference": "QĐ 123/2018 (giả lập)",
                                        "AcceptanceDate": "2018-11-20", "ModelVersionID": m1})
        i2 = db.insert("intervention", {"InterventionID": "INT-2026-001", "InterventionType": "Chống mối",
                                        "Title": "Xử lý mối toàn hệ khung gian giữa", "StartDate": "2026-04-02",
                                        "EndDate": "2026-04-10", "Technique": "Phun thuốc, đặt trạm bả",
                                        "ModelVersionID": m2})
        db.link("intervention_asset", i1, A["C2"], {"ActionDescription": "Bổ chân cột", "DamageID": None})
        db.link("intervention_asset", i2, A["C2"], {"ActionDescription": "Phun thuốc chân cột", "DamageID": d1})
        for k in ("C1", "C3", "C4"):
            db.link("intervention_asset", i2, A[k], {"ActionDescription": "Phun thuốc phòng mối"})

        # chứng cứ
        e = {}
        e["c2_truoc"] = db.insert("evidence", {"EvidenceType": "Ảnh", "Title": "Chân cột C2 trước tu bổ 2018",
                                               "Author": "Ban quản lý", "EvidenceDate": "2018-09-20",
                                               "FileID": F["c2_truoc"], "VerificationStatus": "Đã xác minh",
                                               "Reliability": "Cao", "AccessLevel": "Nội bộ"})
        e["c2_sau"] = db.insert("evidence", {"EvidenceType": "Ảnh", "Title": "Chân cột C2 sau tu bổ 2018",
                                             "EvidenceDate": "2018-11-20", "FileID": F["c2_sau"],
                                             "VerificationStatus": "Đã xác minh", "Reliability": "Cao"})
        e["k1"] = db.insert("evidence", {"EvidenceType": "Ảnh", "Title": "Đầu kèo V2 mục", "EvidenceDate": "2026-03-14",
                                         "FileID": F["k1_muc"], "VerificationStatus": "Đã xác minh", "Reliability": "Cao"})
        e["bia"] = db.insert("evidence", {"EvidenceType": "Bia ký - hoành phi", "Title": "Bia trùng tu năm Tự Đức (giả lập)",
                                          "SourceName": "Bia đá tại sân đình", "VerificationStatus": "Chưa xác minh",
                                          "Reliability": "Trung bình", "ReferenceURI": "Thác bản lưu tại BQL"})
        e["pc"] = db.insert("evidence", {"EvidenceType": "Point cloud", "Title": "Mây điểm KS01", "FileID": F["scan"],
                                         "EvidenceDate": "2026-03-12", "VerificationStatus": "Đã xác minh"})
        db.link("asset_evidence", A["C2"], e["c2_truoc"], {"EvidenceRole": "Trước can thiệp", "InterventionID": i1})
        db.link("asset_evidence", A["C2"], e["c2_sau"], {"EvidenceRole": "Sau can thiệp", "InterventionID": i1})
        db.link("asset_evidence", A["C2"], e["pc"], {"EvidenceRole": "Hư hỏng", "DamageID": d1})
        db.link("asset_evidence", A["K1"], e["k1"], {"EvidenceRole": "Hư hỏng", "DamageID": d3})
        for k in ("C1", "C2", "C3", "C4", "CD1", "K1"):
            db.link("asset_evidence", A[k], e["bia"], {"EvidenceRole": "Lịch sử"})
            if k != "C2":
                db.link("asset_evidence", A[k], e["pc"], {"EvidenceRole": "Hiện trạng"})

        # quan hệ cấu kiện
        for src, dst, typ, joint in [("C1", "CD1", "Đỡ / chịu lực", "Mộng ngõng"), ("C3", "CD1", "Đỡ / chịu lực", "Mộng ngõng"),
                                     ("C2", "CD2", "Đỡ / chịu lực", "Mộng ngõng"), ("C4", "CD2", "Đỡ / chịu lực", "Mộng ngõng"),
                                     ("C1", "XN", "Lắp ghép mộng", "Mộng xuyên"), ("C2", "XN", "Lắp ghép mộng", "Mộng xuyên"),
                                     ("CD1", "K1", "Treo / gác lên", ""), ("DT2", "C2", "Đỡ / chịu lực", "Kê tự do")]:
            db.insert("component_relation", {"SourceAssetID": A[src], "TargetAssetID": A[dst], "RelationType": typ,
                                             "JointName": joint})

        # QA/QC
        db.insert("qa_record", {"CheckType": "Độ chính xác hình học", "FileID": F["scan"], "Result": "Đạt",
                                "Checker": "Phạm D", "CheckDate": "2026-03-20", "Approver": "Chủ nhiệm",
                                "ApprovalStatus": "Đã duyệt", "Note": "RMS đăng ký 2,1 mm < 5 mm"})
        db.insert("qa_record", {"CheckType": "Nghiệm thu mô hình", "AssetID": A["C2"], "Result": "Đạt có điều kiện",
                                "Checker": "Phạm D", "CheckDate": "2026-09-05", "ApprovalStatus": "Chờ duyệt",
                                "Note": "Bổ sung ảnh mặt Bắc"})
        ids.update(project=prj, site=site)
    return ids
