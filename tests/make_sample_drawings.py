"""Tạo bản vẽ mẫu (giả lập) 'Đình mẫu' dạng DXF và PDF vector để thử chức năng Nhập bản vẽ → HBIM.
Mặt bằng 5 gian (2 chái) × 6 hàng cột, có đá tảng, trục, kích thước; mặt cắt có ký hiệu cao độ.
Dùng: python tests/make_sample_drawings.py [thư mục ra]"""
from __future__ import annotations

import sys
from pathlib import Path

BAYS = [2400, 3000, 3600, 3000, 2400]
ROWS = [1500, 1500, 2700, 1500, 1500]
DIAM = {"hien": 260, "quan": 300, "cai": 380}
ROW_T = ["hien", "quan", "cai", "cai", "quan", "hien"]
ELEV = {"±0.000": 0, "+0.450": 450, "+3.000": 3000, "+3.900": 3900, "+5.300": 5300, "+7.400": 7400}


def plan_entities():
    """Trả (đường tròn, đoạn thẳng, chữ) theo mm, gốc tại trục 1-A."""
    xs = [0]
    for b in BAYS:
        xs.append(xs[-1] + b)
    ys = [0]
    for r in ROWS:
        ys.append(ys[-1] + r)
    C, L, T = [], [], []
    for x in xs:
        for y, t in zip(ys, ROW_T):
            d = DIAM[t]
            C.append((x, y, d / 2))
            C.append((x, y, d * 0.85))                     # đá tảng
    for i, x in enumerate(xs):
        L.append((x, -1500, x, ys[-1] + 1500))
        T.append((x, -2100, 300, str(i + 1)))
    for j, y in enumerate(ys):
        L.append((-1500, y, xs[-1] + 1500, y))
        T.append((-2100, y, 300, chr(65 + j)))
    # đường kích thước + chữ số
    for a, b in zip(xs, xs[1:]):
        L.append((a, -900, b, -900))
        T.append(((a + b) / 2, -700, 250, str(b - a)))
    for a, b in zip(ys, ys[1:]):
        L.append((xs[-1] + 900, a, xs[-1] + 900, b))
        T.append((xs[-1] + 1150, (a + b) / 2, 250, str(b - a)))
    # tường hậu, bó nền
    L += [(-900, -900 - 600, xs[-1] + 900, -1500), (-1200, ys[-1] + 1200, xs[-1] + 1200, ys[-1] + 1200)]
    T.append((xs[-1] / 2, -3200, 450, "MẶT BẰNG ĐÌNH MẪU  TL 1:100"))
    return C, L, T, xs, ys


def section_entities(ox):
    """Mặt cắt ngang đơn giản đặt cách mặt bằng ox mm, có ký hiệu cao độ."""
    ys = [0]
    for r in ROWS:
        ys.append(ys[-1] + r)
    h = {"hien": 3000, "quan": 3900, "cai": 5300}
    L, T = [], []
    for y, t in zip(ys, ROW_T):
        L.append((ox + y, 450, ox + y, h[t]))
    mid = ys[-1] / 2
    L += [(ox - 1000, 450, ox + ys[-1] + 1000, 450), (ox - 900, 3000 - 560, ox + mid, 7400),
          (ox + mid, 7400, ox + ys[-1] + 900, 3000 - 560)]
    for s, z in ELEV.items():
        L.append((ox - 1800, z, ox - 1000, z))
        T.append((ox - 2600, z + 120, 250, s))
    T.append((ox + mid, -1500, 450, "MẶT CẮT 1-1  TL 1:100"))
    return L, T


def _parts(parts):
    """Thực thể của một tờ: parts gồm "plan" (mặt bằng) và/hoặc "section" (mặt cắt)."""
    C, L, T, xs, ys = plan_entities()
    if "plan" not in parts:
        C, L, T = [], [], []
    L2, T2 = section_entities(xs[-1] + 12000 if "plan" in parts else 0) if "section" in parts else ([], [])
    return C, L + L2, T + T2


def make_dxf(path, parts=("plan", "section")):
    import ezdxf
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for name in ("COT", "TRUC", "KICH_THUOC", "CHU"):
        doc.layers.add(name)
    C, L, T = _parts(parts)
    for x, y, r in C:
        msp.add_circle((x, y), r, dxfattribs={"layer": "COT"})
    for x1, y1, x2, y2 in L:
        msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": "TRUC"})
    for x, y, h, s in T:
        msp.add_text(s, height=h, dxfattribs={"layer": "CHU"}).set_placement((x, y))
    doc.saveas(path)


def make_pdf(path, scale=100, pages=(("plan", "section"),)):
    """pages: mỗi phần tử là một trang, liệt kê bản vẽ trên trang đó."""
    import pymupdf
    k = 72 / 25.4 / scale                                # mm thực → point trên giấy
    W, H = 1190, 842                                     # A3 ngang
    oy = 600
    font = r"C:\Windows\Fonts\arial.ttf"
    fkw = {"fontfile": font, "fontname": "arialvn"} if Path(font).exists() else {}
    doc = pymupdf.open()
    for parts in pages:
        C, L, T = _parts(parts)
        ox = 120 if "plan" in parts else 400

        def P(x, y):
            return pymupdf.Point(ox + x * k, oy - y * k)
        pg = doc.new_page(width=W, height=H)
        for x, y, r in C:
            pg.draw_circle(P(x, y), r * k, color=(0, 0, 0), width=0.4)
        for x1, y1, x2, y2 in L:
            pg.draw_line(P(x1, y1), P(x2, y2), color=(0, 0, 0), width=0.3)
        for x, y, h, s in T:
            pg.insert_text(P(x, y), s, fontsize=max(5, h * k * 1.4), **fkw)
    doc.save(path)
    doc.close()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "data" / "metadata" / "ban_ve_mau"
    out.mkdir(parents=True, exist_ok=True)
    make_dxf(out / "Dinh_mau_mat_bang_mat_cat.dxf")
    make_pdf(out / "Dinh_mau_mat_bang_mat_cat.pdf")
    # bộ bản vẽ tách tệp: mặt bằng riêng (DXF), mặt cắt riêng (PDF), và một PDF hai trang
    make_dxf(out / "Dinh_mau_mat_bang.dxf", parts=("plan",))
    make_pdf(out / "Dinh_mau_mat_cat.pdf", pages=(("section",),))
    make_pdf(out / "Dinh_mau_2_trang.pdf", pages=(("plan",), ("section",)))
    print("Đã tạo", out)
