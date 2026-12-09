"""Kiểm thử app HBIM Metadata: CSDL, sinh mã, ràng buộc, QA, xuất/nhập, Revit, giao diện (offscreen)."""
from __future__ import annotations

import csv
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from hbim_meta import exchange, qa  # noqa: E402
from hbim_meta.db import MetaDB, ValidationError  # noqa: E402
from hbim_meta.sample import build_sample  # noqa: E402
from hbim_meta.schema import TABLES  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="hbim_meta_"))


def fresh(name="t"):
    db = MetaDB(TMP / f"{name}.hbmeta", "kiểm thử")
    ids = build_sample(db, TMP / f"{name}_tep")
    return db, ids


def test_ids_and_hierarchy():
    db, ids = fresh("ids")
    A = ids["assets"]
    assert ids["site"] == "DLM01"
    assert A["C2"] == "DLM01-DD-GG-KG-CC-002"
    assert A["D1"].startswith(A["CD1"] + "-")              # cấu kiện con mang mã cấu kiện cha
    assert db.next_id("damage").startswith("DG-") and db.next_id("material") == "MAT-005"
    chain = [t for t, _ in db.ancestors("asset", A["D1"])]
    assert chain == ["project", "site", "building", "zone", "system", "asset", "asset"], chain
    faces = db.rows("component_face", '"AssetID"=?', (A["C2"],))
    assert [f["FaceID"] for f in faces] == [A["C2"] + "-FA", A["C2"] + "-FB"]
    print("  Mã phân cấp & chuỗi cha OK")


def test_validation_and_cascade():
    db, ids = fresh("val")
    A = ids["assets"]
    for bad in ({"SystemID": "KHONG-CO", "ComponentType": "Kèo", "TraditionalName": "x", "ModelStatus": "Existing"},
                {"SystemID": db.get("asset", A["C1"])["SystemID"], "ComponentType": "Kèo", "ModelStatus": "Existing"},
                {"SystemID": db.get("asset", A["C1"])["SystemID"], "ComponentType": "Không hợp lệ",
                 "TraditionalName": "x", "ModelStatus": "Existing"}):
        try:
            db.insert("asset", bad)
            raise AssertionError("phải báo lỗi")
        except ValidationError:
            pass
    try:                                                      # vòng lặp cha-con
        db.update("asset", A["CD1"], {"ParentID": A["D1"]})
        raise AssertionError("phải chặn vòng lặp")
    except ValidationError:
        pass
    try:
        db.insert("component_relation", {"SourceAssetID": A["C1"], "TargetAssetID": A["C1"], "RelationType": "Thuộc về"})
        raise AssertionError("phải chặn quan hệ tự thân")
    except ValidationError:
        pass
    # đổi mã cấu kiện → khoá ngoại ở mọi bảng đi theo (ON UPDATE CASCADE)
    nd = db.update("asset", A["C2"], {"AssetID": "DLM01-DD-GG-KG-CC-002B"})
    assert len(db.rows("damage", '"AssetID"=?', (nd,))) == 2
    assert len(db.rows("asset_evidence", '"AssetID"=?', (nd,))) == 4
    # xoá cấu kiện → hư hỏng, liên kết bị xoá dây chuyền, vật liệu/chứng cứ vẫn còn
    dep = db.dependents_count("asset", nd)
    assert dep["Hư hỏng"] == 2
    n_ev = db.count("evidence")
    db.delete("asset", nd)
    assert not db.rows("damage", '"AssetID"=?', (nd,)) and db.count("evidence") == n_ev
    assert db.history("asset", nd)[0]["Action"] == "Xoá"
    print("  Ràng buộc, đổi mã dây chuyền, xoá dây chuyền OK")


def test_related_and_qa():
    db, ids = fresh("rel")
    A = ids["assets"]
    rel = db.related("asset", A["C2"])
    assert {"damage", "intervention", "evidence", "geometry", "material", "survey", "model_version",
            "component_relation", "component_face", "qa_record"} <= set(rel), set(rel)
    assert len(rel["intervention"]) == 2 and rel["intervention"][0]["_other"]["InterventionID"]
    iss = qa.run_checks(db)
    assert any(i.table == "damage" and i.rid == ids["damage"][2] and "Nguy hiểm" in i.message for i in iss)
    assert not [i for i in iss if i.level == qa.ERR], [i for i in iss if i.level == qa.ERR]
    # làm hỏng một tệp → QA báo checksum không khớp
    f = db.get("digital_file", ids["files"]["c2_truoc"])
    db.file_path(f["URI"]).write_bytes(b"da bi sua")
    assert any(i.level == qa.ERR and "Checksum" in i.message for i in qa.run_checks(db))
    print(f"  Hồ sơ liên kết + QA ({len(iss)} mục) OK")


def test_exchange_roundtrip_and_revit():
    db, ids = fresh("ex")
    A = ids["assets"]
    n = exchange.export_json(db, TMP / "all.json")
    db2 = MetaDB(TMP / "copy.hbmeta", "x")
    st = exchange.import_json(db2, TMP / "all.json")
    assert st["insert"] == n and db2.stats() == db.stats()
    st2 = exchange.import_json(db2, TMP / "all.json")         # nhập lại = cập nhật, không nhân đôi
    assert st2["insert"] == 0 and db2.stats() == db.stats()
    # CSV một sổ: xuất → sửa → nhập
    exchange.export_csv(db, "material", TMP / "mat.csv")
    rows = list(csv.reader(open(TMP / "mat.csv", encoding="utf-8-sig")))
    rows[2][rows[0].index("SurfaceFinish")] = "Sơn dầu"
    with open(TMP / "mat.csv", "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(rows)
    st3 = exchange.import_csv(db, "material", TMP / "mat.csv")
    assert st3 == {"insert": 0, "update": 4} and db.get("material", rows[2][0])["SurfaceFinish"] == "Sơn dầu"
    assert exchange.export_csv_all(db, TMP / "csv") > 100 and len(list((TMP / "csv").glob("*.csv"))) == len(TABLES)
    # Revit: xuất tham số, nhập danh sách phần tử
    assert exchange.export_revit(db, TMP / "rv.csv") == db.count("asset")
    with open(TMP / "rv_el.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["ElementId", "Mark", "IfcGuid"])
        w.writerow(["900001", A["C1"], "3x$abc"])
        w.writerow(["900002", "MARK-LA", ""])
        w.writerow(["900003", A["NG"], "0y$def"])
    r = exchange.import_revit(db, TMP / "rv_el.csv", "BIM-REV-02")
    assert r["matched"] == 2 and r["unmatched_marks"] == ["MARK-LA"]
    ml = db.rows("model_link", '"AssetID"=? AND "ModelVersionID"=?', (A["C1"], "BIM-REV-02"))
    assert len(ml) == 1 and ml[0]["BIMElementID"] == "900001" and ml[0]["IfcGuid"] == "3x$abc"
    h = exchange.dossier_html(db, A["C2"])
    assert "Bổ chân cột C2" in h and "Mối mọt" in h
    print("  JSON khứ hồi, CSV sửa-nhập, Revit xuất/nhập, hồ sơ HTML OK")


def test_gui_smoke():
    from PySide6.QtWidgets import QApplication
    from hbim_meta.app import MainWindow
    from hbim_meta.forms import RecordDialog
    app = QApplication.instance() or QApplication([])
    db, ids = fresh("gui")
    db.close()
    w = MainWindow(TMP / "gui.hbmeta")
    w.show()
    aid = ids["assets"]["C2"]
    w.open_record("asset", aid)
    assert w.record.sections.count() >= 10
    w.show_graph()
    assert len(w.graph.scene().items()) > 30
    for t in TABLES:                                        # mọi biểu mẫu dựng được
        RecordDialog(w.db, t.key).close()
    d = RecordDialog(w.db, "damage", prefill={"AssetID": aid})
    d.w["DamageType"].setCurrentText("Nứt")
    d.w["Severity"].setCurrentText("1 - Nhẹ")
    d.w["ObservationDate"].set_value("2026-12-01")
    d._save()
    assert d.result_id and w.db.get("damage", d.result_id)["AssetID"] == aid
    w.register.select_table("asset")
    assert w.register.model.rowCount() == w.db.count("asset")
    w.run_qa()
    assert w.qa_view.rowCount() > 0
    w.db.close()
    w.db = None
    print("  Giao diện: hồ sơ, sơ đồ, biểu mẫu 24 bảng, sổ đăng ký, QA OK")


if __name__ == "__main__":
    test_ids_and_hierarchy()
    test_validation_and_cascade()
    test_related_and_qa()
    test_exchange_roundtrip_and_revit()
    test_gui_smoke()
    print("TẤT CẢ ĐỀU QUA")
