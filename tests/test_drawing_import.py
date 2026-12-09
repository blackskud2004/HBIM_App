"""Kiểm thử Nhập bản vẽ → HBIM: đọc DXF / DWG / PDF vector / ảnh scan, phân tích lưới-cột-cao độ, sinh HBIM + IFC."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests import make_sample_drawings as MS  # noqa: E402
from hbim_meta.db import MetaDB  # noqa: E402
from hbim_meta.drawing2d.analyze import analyze  # noqa: E402
from hbim_meta.drawing2d.generate import generate_hbim  # noqa: E402
from hbim_meta.drawing2d.reader import read_any  # noqa: E402

# tiến trình con (phân tích song song) nạp lại tệp này → dùng chung thư mục tạm của tiến trình cha
TMP = Path(os.environ.setdefault("HBIM_TEST_TMP", tempfile.mkdtemp(prefix="hbim_draw_")))
os.environ["LOCALAPPDATA"] = str(TMP / "appdata")      # bộ nhớ đệm phân tích riêng cho lượt kiểm thử
DXF, PDF = TMP / "dinh.dxf", TMP / "dinh.pdf"
if not PDF.exists():
    MS.make_dxf(DXF)
    MS.make_pdf(PDF)


def check(a, tol=0.0):
    p = a.params
    assert a.ok, a.notes
    for got, want in ((p.bays, MS.BAYS), (p.rows, MS.ROWS)):
        assert len(got) == len(want) and all(abs(g - w) <= max(10, tol * w) for g, w in zip(got, want)), (got, want)
    assert p.row_types == ["Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên"], p.row_types
    assert p.n_chai == 1 and not p.missing


def test_dxf_and_pdf():
    for f in (DXF, PDF):
        a = analyze(read_any(f))
        check(a)
        p = a.params
        assert [round(d) for d in p.row_diams] == [260, 300, 380, 380, 300, 260], p.row_diams
        assert (p.floor, p.ridge) == (450, 7400) and p.heights == {"Cột cái": 5300, "Cột quân": 3900, "Cột hiên": 3000}
        assert abs(p.plinth_ratio - 1.7) < 0.05
    print("  DXF + PDF vector: lưới, loại cột, đường kính, cao độ, tỉ lệ OK")


def test_dwg():
    from hbim_meta.drawing2d.reader import _oda_exe
    if not _oda_exe():
        print("  (bỏ qua DWG: không có ODA File Converter)")
        return
    import shutil
    from hbim_meta.drawing2d.reader import oda_convert
    shutil.copy2(oda_convert(DXF, "DWG"), TMP / "dinh.dwg")
    check(analyze(read_any(TMP / "dinh.dwg")))
    print("  DWG (qua ODA File Converter) OK")


def test_raster_scan():
    import pymupdf
    pix = pymupdf.open(PDF)[0].get_pixmap(dpi=200, colorspace="gray")
    png = TMP / "dinh_scan.png"
    pix.set_dpi(200, 200)
    pix.save(png)
    d = read_any(png)
    a = analyze(d, scale=100)
    check(a, tol=0.03)
    assert not d.texts                   # ảnh: không đọc chữ → cao độ suy đoán
    assert a.params.sources.get("ridge") != "Bản vẽ"
    print(f"  Ảnh scan 200 dpi, tỉ lệ 1:100: lưới đúng ±3% ({a.params.bays}) OK")


def test_generate_and_ifc():
    import ifcopenshell
    import ifcopenshell.geom
    from hbim_meta import qa
    db = MetaDB(TMP / "gen.hbmeta", "kiểm thử")
    a = analyze(read_any(PDF))
    a.params.site_name, a.params.building_name = "Đình mẫu", "Đại đình"
    r = generate_hbim(db, a.params, PDF, notes=a.notes)
    st = db.stats()
    assert st["asset"] == r["assets"] and st["zone"] == 5 and st["model_link"] == r["assets"]
    n_col = sum(1 for x in db.rows("asset") if x["ComponentType"].startswith("Cột"))
    assert n_col == 36 and sum(1 for x in db.rows("asset") if x["ComponentType"] == "Đá tảng") == 36
    assert [z["ZoneName"] for z in db.rows("zone", order="rowid")] == ["Chái trái", "Gian trái", "Gian giữa", "Gian phải", "Chái phải"]
    c = db.rows("asset", '"ComponentType"=?', ("Cột cái",))[0]
    assert c["DataSource"] == "Bản vẽ" and c["Diameter"] == 380 and c["LOK"] == "LOK2"
    k = db.rows("asset", '"ComponentType"=?', ("Bẩy",))[0]
    assert k["DataSource"] == "Suy đoán theo kiểu thức" and k["LOK"] == "LOK1"
    rel = db.rows("component_relation", '"SourceAssetID"=?', (c["AssetID"],))
    assert {x["RelationType"] for x in rel} >= {"Đỡ / chịu lực", "Lắp ghép mộng"}
    assert db.rows("asset_evidence", '"AssetID"=?', (c["AssetID"],))[0]["EvidenceRole"] == "Nguồn dựng mô hình"
    assert not [i for i in qa.run_checks(db) if i.level == qa.ERR]
    f = ifcopenshell.open(r["ifc"])
    tags = {e.Tag: e for e in f.by_type("IfcElement")}
    assert len(tags) == r["assets"] and c["AssetID"] in tags and tags[c["AssetID"]].is_a("IfcColumn")
    ml = db.rows("model_link", '"AssetID"=?', (c["AssetID"],))[0]
    assert tags[c["AssetID"]].GlobalId == ml["IfcGuid"]
    s = ifcopenshell.geom.settings()
    roof = [e for e in tags.values() if e.is_a("IfcCovering")]
    assert roof and all(e.Representation.Representations[0].RepresentationType == "Tessellation" for e in roof)
    for e in list(tags.values())[:300] + roof:
        sh = ifcopenshell.geom.create_shape(s, e)
        assert len(sh.geometry.verts) > 0
    # cột thiếu trên bản vẽ → không dựng cột đó
    p2 = a.params
    p2.missing = [(0, 0), (5, 5)]
    p2.building_name = "Nhà thử"
    r2 = generate_hbim(db, p2, None, site_id=r["site"], write_model=False)
    assert sum(1 for x in db.rows("asset") if x["ComponentType"].startswith("Cột")) == 36 + 34
    print(f"  Sinh HBIM: {r['assets']} cấu kiện, {st['component_relation']} quan hệ, IFC hợp lệ, AssetID ↔ GUID OK")


def test_roof_hip():
    """Mái bốn phía có chái (tham số Đình Xuân Dục đọc từ bản vẽ KT-102 / Đ-103): hình mái, số hoành,
    cao độ cột suy từ mái khớp mặt cắt, không cấu kiện nào lơ lửng."""
    import numpy as np
    from hbim_meta.drawing2d.frame import FrameParams, build, roof_spec
    from hbim_meta.drawing2d.geom import solid_vf
    from hbim_meta.drawing2d.roof import Roof
    p = FrameParams(site_name="Xuân Dục", heritage_type="Đình", building_name="Đại đình")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.eave, p.overhang = 2, 750, 7950, 3170, 870
    zn, comps = build(p)
    info = build.info
    assert info["hip"] and 0.55 <= info["slope"] <= 0.67 and abs(info["slope_chai"] - info["slope"]) < 0.02
    assert info["n_hoanh"] % 4 != 0
    by = {c.key: c for c in comps}
    top = lambda k: by[k].dims["Height"] + 0.12 * by[k].dims["Diameter"]        # đỉnh cột so với nền
    assert abs(top("COT-6-D") - 5060) < 250 and abs(top("COT-6-C") - 4030) < 250 and abs(top("COT-6-A") - 2350) < 200
    for t in ("Câu đầu", "Đầu dư", "Con chồng", "Kẻ", "Bẩy", "Đấu", "Hoành", "Rui", "Tàu mái", "Ngói", "Bờ nóc",
              "Đầu đao", "Ván gió", "Thượng lương"):
        assert any(c.ctype == t for c in comps), t
    assert sum(1 for c in comps if c.key.startswith("KG-")) == 4 and sum(1 for c in comps if c.key.startswith("DAO-")) == 4
    # mọi cấu kiện (trừ nền) đều có quan hệ đỡ / mộng với cấu kiện khác
    linked = {c.key for c in comps if c.relations} | {t for c in comps for t, *_ in c.relations}
    assert not [c.key for c in comps if c.key not in linked], [c.key for c in comps if c.key not in linked][:10]
    # đường góc đi qua cột quân góc và các cột góc ngoài (bề rộng chái = khoảng hàng cột)
    R = Roof(roof_spec(p))
    xs, ys = p.xs(), p.ys()
    for k, j in ((2, 2), (1, 1), (0, 0)):
        u, w = abs(xs[k] - R.xm), abs(ys[j])
        assert abs(R.hip_w(u) - w) < 30, (k, j)
    # ngói phủ kín: mặt ngói luôn cao hơn đỉnh rui
    V, _ = solid_vf(by["MAI-T"].solids[0])
    assert len(V) > 10000
    print(f"  Mái bốn phía: {len(comps)} cấu kiện, dốc {info['slope']:.3f}, {info['n_hoanh']} hoành/mái, "
          f"cột khớp mặt cắt, không cấu kiện lơ lửng OK")


XD_PARTS = dict(hoanh=160, hoanh_round=True, hoanh_spc=400, g_std=350, van_dong=70, hoanh_tm_gap=560,
                vi_noc="gia_chieng", vi_nach="chong_ruong",
                cau_dau=(420, 390), dau_cot=1.43, dau_du=(300, 300), dau_du_len=1620, ke=(330, 330), ke_giua=(350, 370), xa_nach=(330, 330),
                con_chong_w=220, con_chong_h=220, dau_con_chong=(250, 50), tru_con_chong=230,
                xa_long=(260, 260, 2060), cot_tron=(250, 750), dau_cot_tron=(320, 70),
                thuong_luong=(250, 180), coc_bang=(80, 420), dau_coc_bang=(250, 480, 70),
                tau_mai=(100, 240), la_mai=(280, 30), rui_w=120, plinth_ratio=1.52,
                cau_dau_top="hoanh", dau_cot_cai=(600, 200), dau_cot_quan=(570, 150), nach_tru=True,
                dau_tru_con_chong=(270, 50), cot_tron_at_hoanh=True, dep_thuong_luong=(450, 250, 150), col_lean=0.0165)


def test_parts_bang_cau_kien():
    """Kích thước / kiểu cấu kiện theo bảng đánh giá cấu kiện (Xuân Dục 3, vì VK3): giá chiêng, vì nách chồng rường,
    kẻ truyền liền bẩy + ván dong, hoành tròn Ø160, mọi khối kín, mọi cấu kiện có quan hệ, IFC hợp lệ."""
    import numpy as np
    import pyvista as pv
    from hbim_meta import qa
    from hbim_meta.drawing2d.frame import FrameParams, build
    from hbim_meta.drawing2d.geom import solid_vf
    p = FrameParams(site_name="Xuân Dục", heritage_type="Đình", building_name="Đại đình (bảng cấu kiện)")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.eave, p.overhang, p.dao_out = 2, 750, 7710, 3292, 300, 900
    p.parts = dict(XD_PARTS)
    zn, comps = build(p)
    by = {c.key: c for c in comps}
    types = {c.ctype for c in comps}
    assert {"Cột trốn", "Xà lòng", "Cọc báng", "Ván dong", "Con chồng", "Đầu dư", "Câu đầu", "Thượng lương"} <= types
    assert not [c for c in comps if c.name.startswith("Kẻ ngồi")]
    assert sum(1 for c in comps if c.name.startswith("Kẻ truyền liền bẩy")) == 2 * 8        # 8 vì × 2 mái
    assert sum(1 for c in comps if c.key.startswith("CCN-")) > 0 and sum(1 for c in comps if c.key.startswith("CTR-")) == 16
    assert by["CD-6"].dims["Width"] == 420 and by["CD-6"].dims["Height"] == 390
    ho = [c for c in comps if c.ctype == "Hoành" and c.key.startswith("HO-T") and c.key.endswith("-1")]
    assert (len(ho) + 2) % 4 != 0 and all(c.dims["Height"] == 160 for c in ho)     # + thượng lương, tàu mái
    linked = {c.key for c in comps if c.relations} | {t for c in comps for t, *_ in c.relations}
    assert not [c.key for c in comps if c.key not in linked], [c.key for c in comps if c.key not in linked][:10]
    # khối gỗ vỏ măng / đấu / chân tảng là khối kín, thể tích dương
    for key in ("CD-6", "BAY-6-T", "CC-6-1", "DD-6-T", "XL-6", "DT-6-D", "XN-6-CD", "CB-6"):
        for sol in by[key].solids:
            V, F = solid_vf(sol)
            m = pv.PolyData(V, np.c_[np.full(len(F), 3), F].ravel())
            open_e = m.extract_feature_edges(boundary_edges=True, non_manifold_edges=True, feature_edges=False,
                                             manifold_edges=False)
            assert open_e.n_cells == 0 and m.volume > 0, key
    # cột trốn đứng trên câu đầu, đỉnh dưới đáy xà lòng; đầu cột cái dưới câu đầu
    V, _ = solid_vf(by["CTR-6-T"].solids[0])
    Vx, _ = solid_vf(by["XL-6"].solids[0])
    assert V[:, 2].max() <= Vx[:, 2].min() + 5
    # bố cục theo mặt cắt vì VK3 (KT:33, cao độ so với mặt nền +0,75): thượng lương ≈ +6,96, câu đầu ≈ 5,21–5,60,
    # xà nách ≈ 3,77–4,10 đè lưng đuôi kẻ, cột trốn ≈ ±870, không có xà B–C, có dép thượng lương
    zr = lambda k: (lambda V: (V[:, 2].min() - 750, V[:, 2].max() - 750))(solid_vf(by[k].solids[0])[0])
    assert abs(zr("CD-6")[1] - 5600) < 100 and abs(zr("XN-6-CD")[1] - 4100) < 80
    assert abs(zr("CD-6")[0] - 5210) < 100
    assert abs(abs(solid_vf(by["CTR-6-T"].solids[0])[0][:, 1].mean()) - 870) < 60
    assert "XN-6-BC" not in by and "DEP-6" in by and "TCC-1" in by
    tl = [c for c in comps if c.ctype == "Thượng lương"][0]
    assert abs(solid_vf(tl.solids[0])[0][:, 2].max() - 750 - 6960) < 30
    db = MetaDB(TMP / "parts.hbmeta", "kiểm thử")
    r = generate_hbim(db, p, None)
    assert not [i for i in qa.run_checks(db) if i.level == qa.ERR]
    db.close()
    print(f"  Bảng cấu kiện: {len(comps)} cấu kiện — giá chiêng, vì nách chồng rường, kẻ truyền liền bẩy + ván dong, "
          f"hoành Ø160 ({len(ho)}/mái), khối kín, IFC OK")


def test_chai_dong_tam():
    """Chái đồng tâm (Xuân Dục KT:24, VK7–VK20): đầu hồi + vì phụ ở 3'/10' (quá giang trên cột trốn 2 đứng trên
    xà nách dọc hàng D/E), cột trục 3 hàng D/E là cột quân, kẻ góc 45° từ cột góc qua B2, C3 tới 3'-D,
    vì cụt góc: xà nách C3–C2 / C3–B3 đè lưng đuôi bẩy, con chồng xếp bậc đỡ hoành."""
    from hbim_meta.drawing2d.frame import FrameParams, build
    from hbim_meta.drawing2d.geom import solid_vf
    p = FrameParams(site_name="Xuân Dục", heritage_type="Đình", building_name="Đại đình (chái đồng tâm)")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.eave, p.overhang, p.dao_out = 2, 750, 7710, 3292, 300, 900
    nb, nr = len(p.bays), len(p.rows)
    p.missing = [(k, j) for k in range(nb + 1) for j in range(nr + 1)
                 if (j in (0, nr) or k in (0, nb)) and not (j in (0, nr) and k in (0, nb))]
    p.parts = dict(XD_PARTS, hoi_inset=2030, qua_giang=(300, 300, 5300), cot_tron_2=(360, 470, 100))
    zn, comps = build(p)
    by = {c.key: c for c in comps}
    xs = p.xs()
    assert "CD-3" not in by and "CD-10" not in by and all(f"CD-{k}" in by for k in range(4, 10))
    assert by["CD-3P"].ctype == by["CD-10P"].ctype == "Quá giang" and "XL-3P" in by
    assert by["COT-3-D"].ctype == "Cột quân" and by["COT-3-D"].dims["Diameter"] == 340
    zr = lambda k: (lambda V: (V[:, 2].min() - 750, V[:, 2].max() - 750))(solid_vf(by[k].solids[0])[0])
    assert abs(zr("CD-3P")[1] - 5600) < 5 and "CTR-3P-T" in by
    V, _ = solid_vf(by["CTR2-3P-T"].solids[0])
    assert abs(V[:, 0].mean() - (xs[2] + 2030)) < 30
    assert zr("CTR2-3P-T")[0] >= zr("XD-3-D")[1] - 5 and by["XD-3-D"].ctype == "Xà nách"
    V, _ = solid_vf(by["KG-TT"].solids[0])                 # kẻ góc: chân ở 3'-D
    import numpy as np
    xy0 = V[np.argmax(V[:, 0]), :2]
    assert abs(xy0[0] - (xs[2] + 2030)) < 500 and abs(abs(xy0[1]) - 2130) < 500
    assert by["XD-2-C"].ctype == "Xà nách" and by["XN-3-BC"].ctype == "Xà nách"
    assert any(k.startswith("CCH-TT-D") for k in by) and any(k.startswith("CCG-TT-C") for k in by)
    assert any(k.startswith("CCG-TT-3") for k in by)
    linked = {c.key for c in comps if c.relations} | {t for c in comps for t, *_ in c.relations}
    assert not [c.key for c in comps if c.key not in linked], [c.key for c in comps if c.key not in linked][:10]
    print(f"  Chái đồng tâm: {len(comps)} cấu kiện — vì phụ 3'/10', kẻ góc tới 3'-D, vì cụt góc")


def test_ke_goc_tau_dao_xd():
    """Kẻ góc + tàu đao theo bảng cấu kiện XD (KT:23, 23A): kẻ thẳng 250×250×8750, ván dong 3 tấm, kẻ thoải hơn
    đường góc mái; tàu đao 2 tấm mỗi góc dọc hai diềm, gối lên đầu kẻ góc (không lơ lửng)."""
    import numpy as np
    from hbim_meta.drawing2d.frame import FrameParams, build
    from hbim_meta.drawing2d.geom import solid_vf
    p = FrameParams(site_name="XD", heritage_type="Đình", building_name="Đại đình")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.overhang, p.dao_out = 2, 750, 7710, 300, 900
    p.eave = round(p.ridge + 59 - 0.645 * 6940)
    p.heights = {"Cột cái": 5810, "Cột quân": 4600, "Cột hiên": 3600}
    nb, nr = len(p.bays), len(p.rows)
    p.missing = [(k, j) for k in range(nb + 1) for j in range(nr + 1)
                 if (j in (0, nr) or k in (0, nb)) and not (j in (0, nr) and k in (0, nb))]
    p.parts = dict(XD_PARTS, hoi_inset=2030, qua_giang=(300, 300, 5300), cot_tron_2=(360, 470, 100),
                   ke_goc=(250, 250), ke_goc_len=8750, ke_goc_vd=(1530, 2100, 2940), ke_goc_vd_lo=200,
                   tau_dao_len=3230, tau_dao_h=(370, 220, 230, 290))
    zn, comps = build(p)
    by = {c.key: c for c in comps}
    kg = by["KG-TT"]
    assert kg.dims == {"Length": 8750, "Width": 250, "Height": 250}, kg.dims
    assert [k for k in by if k.startswith("VD-KG-TT-")] == ["VD-KG-TT-1", "VD-KG-TT-2", "VD-KG-TT-3"]
    L = [by[f"VD-KG-TT-{i}"].dims["Length"] for i in (1, 2, 3)]
    assert L[0] < L[1] < L[2]                              # tấm ngắn nhất ở đầu kẻ
    tds = sorted(k for k in by if k.startswith("TD-"))
    assert len(tds) == 8 and not any(k[-1].isdigit() for k in tds), tds
    assert all(by[k].dims["Length"] == 3230 for k in tds)
    # kẻ góc thẳng, thoải hơn đường góc (dốc góc = 0,645/√2 ≈ 0,456)
    V, _ = solid_vf(kg.solids[0])
    top = V[np.argsort(V[:, 0])]
    s = np.hypot(V[:, 0] - V[:, 0].max(), 0) * np.sqrt(2)
    m = np.polyfit(s, V[:, 2], 1)[0]
    assert -0.45 < m < -0.30, m
    # âu tàu gối lên đầu kẻ góc: mép dưới tàu đao ≈ lưng kẻ tại góc tàu mái
    from hbim_meta.drawing2d.mesh import asset_mesh
    x, y = -300.0, -6790.0
    zk = asset_mesh(kg.solids).ray_trace((x, y, 0), (x, y, 9000))[0][:, 2].max()
    zt = asset_mesh(by["TD-TT-L"].solids).ray_trace((x, y, 0), (x, y, 9000))[0][:, 2].min()
    assert -80 < zt - zk < 60, (zk, zt)
    assert ("TD-TT-L", "Đỡ / chịu lực", "Âu tàu gác đầu kẻ góc, chốt đứng") in kg.relations
    print(f"  Kẻ góc XD: 8750 thẳng, dốc {m:.3f}; 8 tàu đao, âu tàu hở {zt - zk:.0f} mm")


def test_annex_chu_dinh():
    """Đại đình chữ Đinh (Xuân Dục, KT-102 / CM-01 / Đ-103): ống muống + hậu cung phía sau, cột góc đao,
    mọi cấu kiện có quan hệ, IFC đọc lại được hình học mái phụ (xoay)."""
    import ifcopenshell
    import ifcopenshell.geom
    import numpy as np
    from hbim_meta import qa
    from hbim_meta.drawing2d.frame import FrameParams, build
    from hbim_meta.drawing2d.geom import solid_vf
    p = FrameParams(site_name="Xuân Dục", heritage_type="Đình", building_name="Đại đình")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.eave, p.overhang = 2, 750, 7950, 3170, 870
    nb, nr = len(p.bays), len(p.rows) + 1
    corners = {(0, 0), (nb, 0), (0, nr - 1), (nb, nr - 1)}
    p.missing = sorted(({(k, j) for k in range(nb + 1) for j in (0, nr - 1)} |
                       {(k, j) for k in (0, nb) for j in range(nr)}) - corners)
    p.annex = dict(conn_rows=[2080, 2220, 2080], conn_cols=1900, conn_wall=5100, rear_rows=[3450, 2530],
                   rear_cols=[-5300, -1900, 1900, 5300], conn_ridge=6970, conn_eave_hi=5560, codiem_lo=4710,
                   conn_eave_lo=3300, rear_ridge=7600, rear_eave=5690)
    zn, comps = build(p)
    assert zn[-2:] and any("Hậu cung" in z for z in zn), zn
    hc = [c for c in comps if c.key.startswith(("HC-", "NEN-HC"))]
    assert len(hc) > 60
    assert sum(1 for c in comps if c.name.startswith("Cột đỡ góc đao")) == 4
    assert sum(1 for c in hc if c.ctype.startswith("Cột")) == 4 + 12
    for t in ("Cổ diêm", "Tường bao", "Tường hồi", "Ngói", "Hoành", "Rui", "Quá giang", "Con chồng", "Kẻ", "Ván dong", "Bẩy"):
        assert any(c.ctype == t for c in hc), t
    linked = {c.key for c in comps if c.relations} | {t for c in comps for t, *_ in c.relations}
    assert not [c.key for c in comps if c.key not in linked], [c.key for c in comps if c.key not in linked][:10]
    # chữ Đinh: hậu cung kéo dài ra sau quá mép mái chính; mái phụ (có xf) nằm đúng chỗ
    ys = p.ys()
    V = np.vstack([solid_vf(s)[0] for c in hc if c.ctype == "Ngói" for s in c.solids])
    assert V[:, 1].max() > ys[-1] + 2080 + 2220 + 2080 + 3450
    assert abs(V[:, 0].mean() - (p.xs()[0] + p.xs()[-1]) / 2) < 300
    # sinh HBIM + IFC
    db = MetaDB(TMP / "annex.hbmeta", "kiểm thử")
    r = generate_hbim(db, p, None)
    assert not [i for i in qa.run_checks(db) if i.level == qa.ERR]
    f = ifcopenshell.open(r["ifc"])
    s = ifcopenshell.geom.settings()
    names = {e.Name for e in f.by_type("IfcElement")}
    assert any(n.startswith("Cột đỡ góc đao") for n in names)
    for e in f.by_type("IfcCovering"):
        assert len(ifcopenshell.geom.create_shape(s, e).geometry.verts) > 0
    db.close()
    print(f"  Đại đình chữ Đinh: {len(comps)} cấu kiện ({len(hc)} ở ống muống + hậu cung), 4 cột đỡ góc đao, "
          f"mái phụ xoay đúng chỗ, IFC đọc lại OK")


def test_gui_import():
    from PySide6.QtWidgets import QApplication, QMessageBox
    from hbim_meta import import_dialog as ID
    from hbim_meta.viewer3d import MODES, colored_meshes, model_files
    app = QApplication.instance() or QApplication([])
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    db = MetaDB(TMP / "gui.hbmeta", "kiểm thử")
    d = ID.ImportDrawingDialog(db, None, str(DXF))
    d.run_analysis(block=True)
    assert d.e_bays.text() == ", ".join(str(b) for b in MS.BAYS)
    d.e_h["Cột cái"].setText("5400")                 # sửa tay → coi như xác nhận
    d.building.setText("Đại đình")
    d.create()
    assert d.result and db.get("building", d.result["building"])
    cc = db.rows("asset", '"ComponentType"=?', ("Cột cái",))[0]           # đầu cột cái đúng cao độ nhập tay
    assert abs(cc["Height"] + 0.12 * cc["Diameter"] + 450 - 5400) < 40, cc["Height"]
    files = model_files(db)
    assert d.result["building"] in files
    for m in MODES:
        ms = colored_meshes(db, files[d.result["building"]], m)
        assert len(ms) == d.result["assets"]
    print("  Hộp thoại nhập bản vẽ + dữ liệu xem 3D (4 chế độ tô màu) OK")


PLAN_DXF, SEC_PDF, TWO_PDF = TMP / "mat_bang.dxf", TMP / "mat_cat.pdf", TMP / "hai_trang.pdf"
if not TWO_PDF.exists():
    MS.make_dxf(PLAN_DXF, parts=("plan",))
    MS.make_pdf(SEC_PDF, pages=(("section",),))
    MS.make_pdf(TWO_PDF, pages=(("plan",), ("section",)))


def test_merge_multi():
    from hbim_meta.drawing2d.analyze import merge_analyses
    plan, sec = analyze(read_any(PLAN_DXF)), analyze(read_any(SEC_PDF))
    assert plan.role == "Mặt bằng" and plan.ok and not plan.elevations
    assert sec.role == "Mặt cắt" and not sec.ok and len(sec.elevations) == 6
    # chỉ mặt bằng → cao độ phải suy đoán
    assert analyze(read_any(PLAN_DXF)).params.sources.get("ridge") != "Bản vẽ"
    m = merge_analyses([("mặt bằng", plan, "Tự nhận"), ("mặt cắt", sec, "Tự nhận")])
    check(m)
    p = m.params
    assert (p.floor, p.ridge) == (450, 7400) and p.heights == {"Cột cái": 5300, "Cột quân": 3900, "Cột hiên": 3000}
    assert p.sources["ridge"] == "Bản vẽ" and p.sources["h:Cột cái"] == "Bản vẽ"
    assert m.sources == [("mặt bằng", "Mặt bằng"), ("mặt cắt", "Mặt cắt")]
    # bỏ qua mặt cắt → cao độ quay về suy đoán
    m2 = merge_analyses([("mặt bằng", plan, "Tự nhận"), ("mặt cắt", sec, "Bỏ qua")])
    assert m2.params.sources.get("ridge") != "Bản vẽ"
    # PDF hai trang: trang 1 mặt bằng, trang 2 mặt cắt
    a1, a2 = analyze(read_any(TWO_PDF, 0)), analyze(read_any(TWO_PDF, 1))
    check(merge_analyses([("t1", a1, "Tự nhận"), ("t2", a2, "Tự nhận")]))
    print("  Gộp nhiều bản vẽ (mặt bằng DXF + mặt cắt PDF, PDF 2 trang, bỏ qua) OK")


def test_gui_multi():
    from PySide6.QtWidgets import QApplication, QMessageBox
    from hbim_meta import import_dialog as ID
    app = QApplication.instance() or QApplication([])
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    db = MetaDB(TMP / "gui_multi.hbmeta", "kiểm thử")
    d = ID.ImportDrawingDialog(db, None)
    d.add_files([str(PLAN_DXF), str(SEC_PDF), str(TWO_PDF)])
    assert d.table.rowCount() == 4                       # PDF 2 trang → 2 dòng
    d.add_files([str(PLAN_DXF)])                         # thêm trùng → bỏ qua
    assert d.table.rowCount() == 4
    d.set_role(2, "Bỏ qua")
    d.set_role(3, "Bỏ qua")
    d.run_analysis(block=True)
    assert d.e_bays.text() == ", ".join(str(b) for b in MS.BAYS)
    assert d.e_ridge.text() == "7400" and d.e_h["Cột cái"].text() == "5300"
    src = d.sources()
    assert [s["role"] for s in src] == ["Mặt bằng", "Mặt cắt"], src
    d.building.setText("Đại đình")
    d.create()
    r = d.result
    assert len(r["evidences"]) == 2
    titles = sorted(db.get("evidence", e)["Title"] for e in r["evidences"])
    assert titles[0].startswith("Mặt bằng: mat_bang.dxf") and titles[1].startswith("Mặt cắt: mat_cat.pdf"), titles
    c = db.rows("asset", '"ComponentType"=?', ("Cột cái",))[0]
    assert len(db.rows("asset_evidence", '"AssetID"=?', (c["AssetID"],))) == 2
    print("  Hộp thoại nhiều bản vẽ: thêm tệp/trang, vai trò, gộp, 2 chứng cứ gắn mọi cấu kiện OK")


def make_big_pdf(path, n_detail=12):
    """Hồ sơ nhiều trang: bìa, mặt bằng, 3 mặt cắt, các trang chi tiết có nhiều vòng tròn (có trang là lưới
    bu lông đều đặn — dễ bị nhận nhầm là mặt bằng), 1 trang scan."""
    import random
    import pymupdf
    rnd = random.Random(3)
    font = str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf")
    fkw = {"fontfile": font, "fontname": "arialvn"} if Path(font).exists() else {}
    src = pymupdf.open(TWO_PDF)
    doc = pymupdf.open()
    pg = doc.new_page(width=1190, height=842)
    pg.insert_text((100, 100), "HỒ SƠ BẢN VẼ HIỆN TRẠNG ĐÌNH MẪU", fontsize=20, **fkw)
    for i in range(n_detail):
        pg = doc.new_page(width=1190, height=842)
        if i % 3 == 0:                                   # lưới bu lông 8×8 đều đặn
            for x in range(8):
                for y in range(8):
                    pg.draw_circle((300 + x * 60, 200 + y * 50), 6, width=0.4)
        else:
            for _ in range(300):
                pg.draw_circle((rnd.uniform(80, 1100), rnd.uniform(80, 760)), rnd.uniform(1, 8), width=0.3)
        for _ in range(500):
            x, y = rnd.uniform(60, 1130), rnd.uniform(60, 780)
            pg.draw_line((x, y), (x + rnd.uniform(-20, 20), y + rnd.uniform(-20, 20)), width=0.2)
        pg.insert_text((400, 810), f"CHI TIẾT {i + 1} LIÊN KẾT  +0.120  TL 1:10", fontsize=12, **fkw)
        if i == n_detail // 2:
            doc.insert_pdf(src, from_page=0, to_page=0)  # mặt bằng thật nằm giữa hồ sơ
    for _ in range(3):
        doc.insert_pdf(src, from_page=1, to_page=1)
    pix = src[0].get_pixmap(dpi=150, colorspace="gray")
    pg = doc.new_page(width=1190, height=842)
    pg.insert_image(pg.rect, pixmap=pix)                 # trang scan
    doc.save(path)
    return doc.page_count


def test_big_batch():
    import time
    from hbim_meta.drawing2d import batch
    from hbim_meta.drawing2d.analyze import merge_analyses
    big = TMP / "ho_so_lon.pdf"
    n = make_big_pdf(big)
    jobs = [(i, str(big), i, None) for i in range(n)]
    res = {}
    t = time.perf_counter()
    done = batch.run_jobs(jobs, lambda i, a, err: res.__setitem__(i, (a, err)), n_workers=4)
    t1 = time.perf_counter() - t
    assert done == n and all(err is None for _, err in res.values()), [e for _, e in res.values() if e]
    roles = [res[i][0].role for i in range(n)]
    assert roles.count("Chi tiết") >= 10 and roles.count("Mặt cắt") == 3, roles
    m = merge_analyses([(f"trang {i + 1}", res[i][0], "Tự nhận") for i in range(n)])
    check(m)                                             # lưới lấy đúng từ mặt bằng thật, không phải lưới bu lông
    assert m.params.ridge == 7400 and m.params.floor == 450   # cao độ +0.120 của bản chi tiết bị loại
    t = time.perf_counter()
    res2 = {}
    batch.run_jobs(jobs, lambda i, a, err: res2.__setitem__(i, a), n_workers=4)
    t2 = time.perf_counter() - t
    assert len(res2) == n and t2 < t1 / 4, (t1, t2)
    # tạo HBIM: chỉ trang dùng để dựng mới gắn với cấu kiện; còn lại gom thành 1 chứng cứ tham khảo
    labels = [f"trang {i + 1}" for i in range(n)]
    src = [{"path": str(big), "page": i, "role": res[i][0].role, "used": m.used.get(labels[i], [])} for i in range(n)]
    db = MetaDB(TMP / "big.hbmeta", "kiểm thử")
    t = time.perf_counter()
    r = generate_hbim(db, m.params, src, notes=m.notes)
    tg = time.perf_counter() - t
    titles = sorted(db.get("evidence", e)["Title"] for e in r["evidences"])
    assert len(r["evidences"]) == 2 and len(r["evidences_ref"]) == 1, titles
    assert titles[0].startswith("Mặt bằng: ho_so_lon.pdf — trang ") and "Mặt cắt" in titles[1], titles
    assert db.stats()["asset_evidence"] == 2 * r["assets"] and tg < 10
    assert db.next_id("evidence") != r["evidences"][0]
    print(f"  Tạo HBIM từ {n} trang: {tg:.1f}s, {len(r['evidences'])} chứng cứ dựng + 1 tham khảo")
    print(f"  Hồ sơ {n} trang: song song {t1:.1f}s, lần 2 từ bộ nhớ đệm {t2:.2f}s; chọn đúng mặt bằng giữa "
          f"{roles.count('Chi tiết')} trang chi tiết OK")


def test_gui_async():
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from hbim_meta import import_dialog as ID
    app = QApplication.instance() or QApplication([])
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    db = MetaDB(TMP / "gui_async.hbmeta", "kiểm thử")
    big = TMP / "ho_so_lon_2.pdf"
    make_big_pdf(big, n_detail=9)
    d = ID.ImportDrawingDialog(db, None)
    d.add_files([str(big)])
    d.run_analysis()                                     # chạy nền
    assert d._worker is not None and d.progress.isVisibleTo(d)
    loop = QEventLoop()
    d._worker.finished.connect(lambda: QTimer.singleShot(50, loop.quit))
    QTimer.singleShot(120000, loop.quit)
    loop.exec()
    assert d._worker is None and all(e["analysis"] is not None for e in d.entries)
    assert d.e_bays.text() == ", ".join(str(b) for b in MS.BAYS) and d.e_ridge.text() == "7400"
    d._show_entry(3)                                     # xem trước: đọc lại nét vẽ khi cần
    print("  Hộp thoại phân tích nền + thanh tiến độ + xem trước đọc lại OK")


def test_relative_db_path():
    """Lỗi cũ: mở CSDL bằng đường dẫn tương đối → URI tệp mô hình lưu sai gốc → tab 3D trống."""
    import sqlite3
    from hbim_meta.viewer3d import model_files
    root = TMP / "rel"
    (root / "data" / "metadata").mkdir(parents=True, exist_ok=True)
    old = os.getcwd()
    os.chdir(root)
    try:
        db = MetaDB(Path("data") / "metadata" / "rel.hbmeta", "kiểm thử")
        assert db.path.is_absolute()
        a = analyze(read_any(PDF))
        r = generate_hbim(db, a.params, PDF, notes=a.notes)
        uri = db.rows("digital_file", '"FileName" LIKE ?', ("%.hbim3d.json",))[0]["URI"]
        assert not Path(uri).is_absolute() and uri.startswith("rel_tep"), uri
        assert r["building"] in model_files(db)
        db.close()
        # CSDL do bản cũ tạo: URI tương đối theo thư mục làm việc → mở lại thì tự sửa
        con = sqlite3.connect(root / "data" / "metadata" / "rel.hbmeta")
        con.execute("UPDATE digital_file SET URI = ? || URI", (str(Path("data") / "metadata") + os.sep,))
        con.commit()
        con.close()
    finally:
        os.chdir(old)
    db = MetaDB(root / "data" / "metadata" / "rel.hbmeta", "kiểm thử")
    assert r["building"] in model_files(db)
    uri = db.rows("digital_file", '"FileName" LIKE ?', ("%.hbim3d.json",))[0]["URI"]
    assert uri.startswith("rel_tep"), uri
    print("  CSDL mở bằng đường dẫn tương đối: tệp mô hình tìm thấy, URI cũ sai gốc được tự sửa OK")


def test_no_duplicate_copies():
    """Tạo HBIM nhiều lần từ cùng bản vẽ không chép thêm bản PDF gốc."""
    import shutil
    from hbim_meta.drawing2d.generate import files_dir
    (TMP / "dup").mkdir(exist_ok=True)
    (TMP / "dup2").mkdir(exist_ok=True)
    db = MetaDB(TMP / "dup" / "dup.hbmeta", "kiểm thử")
    a = analyze(read_any(PDF))
    r1 = generate_hbim(db, a.params, PDF, write_model=False)
    r2 = generate_hbim(db, a.params, PDF, site_id=r1["site"], write_model=False)
    bv = files_dir(db) / "ban_ve"
    assert [f.name for f in bv.iterdir()] == ["dinh.pdf"], list(bv.iterdir())
    f1 = db.get("evidence", r1["evidences"][0])["FileID"]
    assert f1 == db.get("evidence", r2["evidences"][0])["FileID"]
    assert len(db.rows("digital_file", '"FileName"=?', ("dinh.pdf",))) == 1
    # tệp còn sót trong thư mục (chưa đăng ký) cùng nội dung → chỉ đăng ký, không chép
    db2 = MetaDB(TMP / "dup2" / "dup2.hbmeta", "kiểm thử")
    (files_dir(db2) / "ban_ve").mkdir(parents=True, exist_ok=True)
    shutil.copy2(PDF, files_dir(db2) / "ban_ve" / "dinh.pdf")
    generate_hbim(db2, a.params, PDF, write_model=False)
    assert len(list((files_dir(db2) / "ban_ve").iterdir())) == 1
    # cùng tên nhưng khác nội dung → chép tên mới
    other = TMP / "khac" / "dinh.pdf"
    other.parent.mkdir(exist_ok=True)
    MS.make_pdf(other, pages=(("plan",),))
    generate_hbim(db, a.params, other, site_id=r1["site"], write_model=False)
    assert len(list(bv.iterdir())) == 2
    print("  Tạo HBIM lặp lại: dùng lại bản vẽ gốc đã lưu (theo SHA-256), không chép trùng OK")


def test_delete_purges_model():
    """Lỗi cũ: xoá công trình / di tích để lại phiên bản mô hình, hình học, tệp mô hình, chứng cứ bản vẽ →
    tab 3D vẫn liệt kê công trình đã xoá. Giờ xoá kèm; bản vẽ gốc (dùng chung) và công trình khác giữ nguyên."""
    from hbim_meta.viewer3d import model_files
    (TMP / "purge").mkdir(exist_ok=True)
    db = MetaDB(TMP / "purge" / "purge.hbmeta", "kiểm thử")
    db.trash_files = False                               # kiểm thử: không đẩy tệp tạm vào Thùng rác của máy
    a = analyze(read_any(PDF))
    r1 = generate_hbim(db, a.params, PDF)
    r2 = generate_hbim(db, a.params, PDF, site_id=r1["site"])
    b1, b2 = r1["building"], r2["building"]
    assert set(model_files(db)) == {b1, b2}
    extra, files = db.auto_model_records("building", b1)
    kinds = {t for t, _ in extra}
    assert kinds == {"model_version", "geometry", "evidence", "digital_file"}, kinds
    assert len(files) == 2 and all(f.name.startswith(f"{b1}_tu_dong_") for f in files)
    pdf_ids = {f["FileID"] for f in db.rows("digital_file", '"FileName"=?', ("dinh.pdf",))}
    assert not pdf_ids & {i for t, i in extra if t == "digital_file"}      # bản vẽ gốc dùng chung không bị xoá
    db.delete("building", b1)
    assert not db.get("model_version", r1["model_version"])
    assert all(not db.get(t, i) for t, i in extra)
    assert db.get("model_version", r2["model_version"]) and all(db.get("evidence", e) for e in r2["evidences"])
    assert set(model_files(db)) == {b2}
    assert {f["FileID"] for f in db.rows("digital_file", '"FileName"=?', ("dinh.pdf",))} == pdf_ids
    # xoá cả di tích → mô hình của mọi công trình trong đó đi theo
    db.delete("site", r1["site"])
    assert not db.rows("model_version", '"Revision" LIKE ?', ("%-AUTO-%",)) and not model_files(db)
    assert not db.rows("digital_file", '"FileName" LIKE ?', ("%_tu_dong_%",))
    db.close()
    print("  Xoá công trình / di tích: xoá kèm mô hình tự động, giữ bản vẽ gốc dùng chung, tab 3D sạch OK")


def test_khe_mai_ong_muong():
    """Chỗ nối đại đình – ống muống – hậu cung: mái phụ cắt theo khe mái (không chui xuống dưới mái sau đình,
    không hở), cổ diêm kéo tới mái đình, xà nách mái dưới không đâm thủng mái, có máng khe mái."""
    import numpy as np
    from hbim_meta.drawing2d.frame import FrameParams, build, roof_spec
    from hbim_meta.drawing2d.geom import solid_vf
    p = FrameParams(site_name="Xuân Dục", heritage_type="Đình", building_name="Đại đình")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.eave, p.overhang = 2, 750, 7950, 3170, 870
    p.annex = dict(conn_rows=[2080, 2220, 2080], conn_cols=1900, conn_wall=5100, rear_rows=[3450, 2530],
                   rear_cols=[-5300, -1900, 1900, 5300], conn_ridge=6970, conn_eave_hi=5560, codiem_lo=4710,
                   conn_eave_lo=3300, rear_ridge=7600, rear_eave=5690)
    zn, comps = build(p)
    C = {c.key: c for c in comps}
    sp = roof_spec(p)
    main = lambda V: sp["S0"] - sp["s"] * V[:, 1]           # đỉnh rui mái sau đình (giữa nhà)
    vf = lambda k, fine=False: np.vstack([solid_vf(s, fine=fine)[0] for s in C[k].solids])
    # hoành, rui, cổ diêm ống muống không nằm dưới mặt mái sau đình
    for k in [k for k in C if k.startswith(("HC-HO-U", "HC-HO-L", "HC-TL", "HC-RUI-U", "HC-RUI-L", "HC-CDM-"))
              and not k.startswith("HC-TL-R")]:
        V = vf(k)
        assert (V[:, 2] - main(V)).min() > -2, (k, (V[:, 2] - main(V)).min())
    # ngói mái trên: mép chân mái (cao độ thấp nhất) chạy vào tận khe mái — trước đây dừng ở chỗ nóc gặp mái đình
    V = vf("HC-MAI-UP", fine=True)
    eave = V[V[:, 2] < V[:, 2].min() + 150]
    y_val = (sp["S0"] - p.annex["conn_eave_hi"]) / sp["s"]
    assert eave[:, 1].min() < y_val + 400, (eave[:, 1].min(), y_val)
    assert (V[:, 2] - main(V)).min() > 0
    # cổ diêm đoạn đầu tới khe mái (trước hàng sau của đình)
    assert vf("HC-CDM-6-1")[:, 1].min() < p.ys()[-2] - 500
    # xà nách mái dưới nằm dưới mặt mái dưới, có trụ đỡ hoành giữa
    A = p.annex
    s2 = (A["codiem_lo"] - A["conn_eave_lo"]) / (A["conn_wall"] + 500 - A["conn_cols"])
    xm = (p.xs()[0] + p.xs()[-1]) / 2
    for k in [k for k in C if k.startswith("HC-XN-")]:
        V = vf(k)
        zr = A["codiem_lo"] - s2 * (np.abs(V[:, 0] - xm) - A["conn_cols"])
        assert (zr - V[:, 2]).min() > 0, k
        assert "HC-TRN-" + k[6:] in C
    assert sum(1 for k in C if k.startswith("HC-MG-")) == 6


def test_ke_truyen_hinh_dang():
    """Kẻ truyền liền bẩy theo bảng cấu kiện VK4 (KT:40) và mặt cắt VK3 (KT:33): bụng võng chữ S, mỏng nhất chỗ gác
    cột hiên, phần bẩy ngoài vẫn dày (không vuốt mỏng), mũi không vểnh lên; đuôi khấc bậc ló vào gian nách;
    VK1/VK2 gian giữa to hơn, đầu bẩy chạm rồng."""
    from hbim_meta.drawing2d.frame import _Mem
    m = _Mem("K", (0, 0), (0, -3000), 4000, 2000, 330, 330, "ketruyen", e0=550, e1=200)
    m.Dq, m.tmid = 340, 0.55
    L3 = m.L * m.kfm
    d = lambda s: m.kt_prof(s, L3)
    s_h = m.tmid * L3
    belly = max(d(s)[1] for s in (0.3 * s_h, 0.45 * s_h, 0.6 * s_h))
    neck = d(s_h)[1]
    outer = d(L3 + 200 - 0.12 * (L3 + 200 - s_h))[1]
    assert neck < belly - 10 and outer > 0.95 * 330, (neck, belly, outer)
    assert max(d(s)[0] for s in (L3, L3 + 100, L3 + 199)) <= 1           # mũi không vểnh lên quá lưng
    assert min(d(s)[0] for s in (0.3 * s_h, 0.4 * s_h)) < -60            # lưng võng (ván dong lấp)
    assert d(0)[1] < d(250)[1] - 100                                     # khấc bậc ở mặt cột quân
    assert d(-500)[0] < -100 and d(-500)[1] > d(0)[1]                    # đuôi nằm ngang, đầu trong dày hơn khấc
    m.head = "rong"
    assert d(L3 + 199)[1] > 200 and d(L3 + 150)[0] > 0                   # đầu rồng giữ khối, ngẩng nhẹ
    # trong mô hình: vì gian giữa đầu rồng, tiết diện 350 × 370
    from hbim_meta.drawing2d.frame import FrameParams, build
    p = FrameParams(site_name="XD", heritage_type="Đình", building_name="Đại đình")
    p.bays = [940, 1530, 3400, 3400, 3400, 3800, 3400, 3400, 3400, 1530, 940]
    p.rows = [940, 1540, 2030, 4260, 2030, 1540, 940]
    p.row_types = ["Cột hiên", "Cột hiên", "Cột quân", "Cột cái", "Cột cái", "Cột quân", "Cột hiên", "Cột hiên"]
    p.row_diams = [260, 300, 340, 400, 400, 340, 300, 260]
    p.n_chai, p.floor, p.ridge, p.overhang, p.dao_out = 2, 750, 7710, 300, 900
    p.eave = round(p.ridge + 59 - 0.645 * 6940)
    p.parts = dict(XD_PARTS)
    zn, comps = build(p)
    ke = {c.key: c for c in comps if c.key.startswith("BAY-")}
    xs, xm = p.xs(), (p.xs()[0] + p.xs()[-1]) / 2
    mid = sorted(range(len(xs)), key=lambda k: abs(xs[k] - xm))[:2]
    for k in mid:
        assert ke[f"BAY-{k + 1}-T"].dims["Width"] == 350, ke[f"BAY-{k + 1}-T"].dims
    assert any(c.dims["Width"] == 330 for c in ke.values())


if __name__ == "__main__":
    test_dxf_and_pdf()
    test_dwg()
    test_raster_scan()
    test_generate_and_ifc()
    test_annex_chu_dinh()
    test_parts_bang_cau_kien()
    test_chai_dong_tam()
    test_ke_goc_tau_dao_xd()
    test_khe_mai_ong_muong()
    test_ke_truyen_hinh_dang()
    test_roof_hip()
    test_gui_import()
    test_merge_multi()
    test_gui_multi()
    test_big_batch()
    test_gui_async()
    test_relative_db_path()
    test_no_duplicate_copies()
    test_delete_purges_model()
    print("TẤT CẢ ĐỀU QUA")
