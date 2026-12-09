"""Đọc bản vẽ 2D thành các nguyên tố hình học chung: đoạn thẳng, đường tròn, hình chữ nhật nhỏ, chữ.

Hỗ trợ: DXF (ezdxf), DWG (qua ODA File Converter), PDF vector (PyMuPDF), PDF scan và ảnh (OpenCV).
Toạ độ trả về theo đơn vị bản vẽ, trục y hướng lên. unit_mm = số mm thực tế ứng với 1 đơn vị bản vẽ
(None nếu chưa biết — bộ phân tích sẽ tự suy ra từ kích thước ghi trên bản vẽ hoặc từ lưới cột).
"""
from __future__ import annotations

import glob
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

PT_MM = 25.4 / 72.0          # 1 point PDF = 0.3528 mm giấy
INSUNITS_MM = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}


@dataclass
class Text:
    x: float
    y: float
    h: float
    s: str


@dataclass
class Drawing2D:
    source: str
    kind: str                                   # dxf | pdf-vector | raster
    lines: np.ndarray = field(default_factory=lambda: np.zeros((0, 4)))
    circles: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    rects: np.ndarray = field(default_factory=lambda: np.zeros((0, 4)))   # cx, cy, w, h (ô vuông nhỏ: cột vuông)
    texts: list[Text] = field(default_factory=list)
    unit_mm: float | None = None                # mm thực / đơn vị bản vẽ (đã gồm tỉ lệ)
    paper_mm: float | None = None               # mm giấy / đơn vị bản vẽ (PDF, ảnh) — nhân với mẫu số tỉ lệ
    scale_texts: list[int] = field(default_factory=list)
    image: np.ndarray | None = None             # ảnh nền (raster) để xem trước
    bounds: tuple = (0, 0, 1, 1)
    notes: list[str] = field(default_factory=list)
    pages: int = 1

    def finish(self):
        self.lines = np.asarray(self.lines, float).reshape(-1, 4)
        self.circles = np.asarray(self.circles, float).reshape(-1, 3)
        self.rects = np.asarray(self.rects, float).reshape(-1, 4)
        pts = []
        if len(self.lines):
            pts += [self.lines[:, :2], self.lines[:, 2:]]
        if len(self.circles):
            pts.append(self.circles[:, :2])
        if self.texts:
            pts.append(np.array([[t.x, t.y] for t in self.texts]))
        if pts:
            p = np.vstack(pts)
            lo, hi = np.percentile(p, 0.2, axis=0), np.percentile(p, 99.8, axis=0)
            self.bounds = (float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1]))
        for t in self.texts:
            for m in re.finditer(r"1\s*[:/]\s*(\d{2,4})\b", t.s):
                v = int(m.group(1))
                if v in (10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 500, 1000):
                    self.scale_texts.append(v)
        return self


# ── DXF / DWG ────────────────────────────────────────────────────────────────────────────────
def _oda_exe() -> str | None:
    for pat in (r"C:\Program Files\ODA\ODAFileConverter*\ODAFileConverter.exe",
                r"C:\Program Files (x86)\ODA\ODAFileConverter*\ODAFileConverter.exe"):
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[-1]
    return None


def oda_convert(src: str | Path, fmt: str = "DXF", version: str = "ACAD2018") -> Path:
    """Chuyển DWG↔DXF bằng ODA File Converter. Chạy trong thư mục tạm tên không dấu và bỏ các biến môi trường
    QT_* (ODA là ứng dụng Qt — kế thừa QT_QPA_PLATFORM của tiến trình gọi sẽ làm nó sập)."""
    import os
    import shutil
    import subprocess
    import tempfile
    exe = _oda_exe()
    if not exe:
        raise RuntimeError("Đọc DWG cần ODA File Converter (miễn phí, opendesign.com) — hoặc lưu bản vẽ "
                           "thành DXF từ AutoCAD rồi nhập lại.")
    src = Path(src)
    work = Path(tempfile.mkdtemp(prefix="hbim_oda_"))
    (work / "in").mkdir()
    (work / "out").mkdir()
    inp = work / "in" / ("src" + src.suffix.lower())
    shutil.copy2(src, inp)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("QT_")}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run([exe, str(work / "in"), str(work / "out"), version, fmt, "0", "1", "*" + inp.suffix.upper()],
                       env=env, capture_output=True, timeout=300, creationflags=flags)
    outs = list((work / "out").glob("*." + fmt.lower())) + list((work / "out").glob("*." + fmt.upper()))
    if not outs:
        raise RuntimeError(f"ODA File Converter không chuyển được tệp (mã {r.returncode}).")
    return outs[0]


def read_cad(path: str | Path) -> Drawing2D:
    import ezdxf
    from ezdxf import recover
    p = Path(path)
    if p.suffix.lower() == ".dwg":
        dxf = oda_convert(p, "DXF")
        try:
            doc = ezdxf.readfile(str(dxf))
        except ezdxf.DXFStructureError:
            doc, _ = recover.readfile(str(dxf))
        note = f"DWG chuyển sang DXF qua ODA File Converter ({Path(_oda_exe()).parent.name})"
    else:
        try:
            doc = ezdxf.readfile(str(p))
        except ezdxf.DXFStructureError:
            doc, _ = recover.readfile(str(p))
        note = "DXF"
    d = Drawing2D(str(p), "dxf")
    d.notes.append(note)
    units = int(doc.header.get("$INSUNITS", 0) or 0)
    if units in INSUNITS_MM:
        d.unit_mm = INSUNITS_MM[units]
        d.notes.append(f"Đơn vị bản vẽ khai báo: {d.unit_mm:g} mm/đơn vị ($INSUNITS={units})")
    L, C, R, T = [], [], [], []

    def visit(e, depth=0):
        t = e.dxftype()
        try:
            if t == "LINE":
                s, en = e.dxf.start, e.dxf.end
                L.append((s.x, s.y, en.x, en.y))
            elif t in ("LWPOLYLINE", "POLYLINE"):
                pts = [(v[0], v[1]) for v in (e.get_points("xy") if t == "LWPOLYLINE" else
                                               [(q.dxf.location.x, q.dxf.location.y) for q in e.vertices])]
                closed = e.closed if t == "LWPOLYLINE" else e.is_closed
                if closed and len(pts) >= 3:
                    pts_c = pts + [pts[0]]
                else:
                    pts_c = pts
                for a, b in zip(pts_c, pts_c[1:]):
                    L.append((a[0], a[1], b[0], b[1]))
                if closed and len(pts) == 4:
                    a = np.array(pts)
                    w, h = np.ptp(a[:, 0]), np.ptp(a[:, 1])
                    if w > 0 and h > 0 and 0.75 < w / h < 1.33:
                        R.append((a[:, 0].mean(), a[:, 1].mean(), w, h))
            elif t == "CIRCLE":
                c = e.dxf.center
                C.append((c.x, c.y, e.dxf.radius))
            elif t == "ARC":
                c, r = e.dxf.center, e.dxf.radius
                a0, a1 = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
                L.append((c.x + r * math.cos(a0), c.y + r * math.sin(a0), c.x + r * math.cos(a1), c.y + r * math.sin(a1)))
            elif t in ("TEXT", "ATTRIB"):
                ins = e.dxf.insert
                T.append(Text(ins.x, ins.y, float(e.dxf.get("height", 1) or 1), e.dxf.text))
            elif t == "MTEXT":
                ins = e.dxf.insert
                T.append(Text(ins.x, ins.y, float(e.dxf.get("char_height", 1) or 1), e.plain_text()))
            elif t == "DIMENSION":
                try:
                    m = e.get_measurement()
                    if isinstance(m, (int, float)) and m > 0:
                        tp = e.dxf.get("text_midpoint") or e.dxf.defpoint
                        T.append(Text(tp.x, tp.y, 1.0, f"{m:.0f}"))
                except Exception:
                    pass
            elif t == "INSERT" and depth < 6:
                for v in e.virtual_entities():
                    visit(v, depth + 1)
        except Exception:
            pass
    for e in doc.modelspace():
        visit(e)
    d.lines, d.circles, d.rects, d.texts = L, C, R, T
    return d.finish()


# ── PDF ──────────────────────────────────────────────────────────────────────────────────────
def pdf_page_count(path) -> int:
    import pymupdf
    with pymupdf.open(str(path)) as doc:
        return doc.page_count


def read_pdf(path: str | Path, page: int = 0, dpi: int = 200) -> Drawing2D:
    import pymupdf
    doc = pymupdf.open(str(path))
    pg = doc[page]
    H = pg.rect.height
    d = Drawing2D(str(path), "pdf-vector")
    d.pages = doc.page_count
    L, C, R, T = [], [], [], []
    paths = pg.get_drawings()
    for pth in paths:
        items = pth["items"]
        kinds = [it[0] for it in items]
        r = pth["rect"]
        # đường tròn: đường dẫn gồm toàn đường cong Bezier, khung bao gần vuông
        if kinds and all(k == "c" for k in kinds) and len(kinds) >= 4 and r.width > 0 and \
                0.85 < r.width / max(r.height, 1e-9) < 1.18:
            C.append(((r.x0 + r.x1) / 2, H - (r.y0 + r.y1) / 2, (r.width + r.height) / 4))
            continue
        for it in items:
            if it[0] == "l":
                a, b = it[1], it[2]
                L.append((a.x, H - a.y, b.x, H - b.y))
            elif it[0] == "c":
                a, b = it[1], it[4]
                L.append((a.x, H - a.y, b.x, H - b.y))
            elif it[0] == "re":
                q = it[1]
                x0, y0, x1, y1 = q.x0, H - q.y1, q.x1, H - q.y0
                L += [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]
                w, h = x1 - x0, y1 - y0
                if w > 0 and h > 0 and 0.75 < w / h < 1.33:
                    R.append(((x0 + x1) / 2, (y0 + y1) / 2, w, h))
            elif it[0] == "qu":
                q = it[1]
                pts = [q.ul, q.ur, q.lr, q.ll, q.ul]
                for a, b in zip(pts, pts[1:]):
                    L.append((a.x, H - a.y, b.x, H - b.y))
    for blk in pg.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            for sp in ln.get("spans", []):
                s = sp["text"].strip()
                if s:
                    x0, y0, x1, y1 = sp["bbox"]
                    T.append(Text((x0 + x1) / 2, H - (y0 + y1) / 2, y1 - y0, s))
    d.lines, d.circles, d.rects, d.texts = L, C, R, T
    d.paper_mm = PT_MM
    n_items = sum(len(p["items"]) for p in paths)
    d.notes.append(f"PDF trang {page + 1}/{doc.page_count}: {n_items} nét vẽ, {len(T)} cụm chữ")
    if n_items < 30 and _image_cover(pg) > 0.4:   # gần như không có nét vector, có ảnh lớn → bản scan
        img = _render(pg, dpi)
        doc.close()
        dr = read_raster_array(img, str(path), paper_mm_per_px=25.4 / dpi)
        k = dpi / 72.0                       # chữ (nếu bản scan có lớp OCR) đổi từ point sang pixel
        dr.texts = [Text(t.x * k, t.y * k, t.h * k, t.s) for t in T]
        dr.pages = d.pages
        dr.notes = [f"PDF trang {page + 1}: không có nét vector (bản scan) → nhận dạng ảnh ở {dpi} dpi"] + dr.notes
        return dr.finish()
    d.image = None
    doc.close()
    return d.finish()


def _image_cover(pg) -> float:
    """Tỉ lệ diện tích trang bị ảnh (raster) phủ — để nhận ra trang scan."""
    area = max(pg.rect.width * pg.rect.height, 1e-9)
    tot = 0.0
    try:
        for info in pg.get_image_info():
            x0, y0, x1, y1 = info["bbox"]
            tot += max(0.0, x1 - x0) * max(0.0, y1 - y0)
    except Exception:
        return 1.0
    return min(tot / area, 1.0)


def _render(pg, dpi):
    pix = pg.get_pixmap(dpi=dpi, colorspace="gray")
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()


# ── ảnh / scan ───────────────────────────────────────────────────────────────────────────────
def read_image(path: str | Path) -> Drawing2D:
    from PIL import Image
    im = Image.open(str(path))
    dpi = im.info.get("dpi", (200, 200))[0] or 200
    arr = np.asarray(im.convert("L"))
    d = read_raster_array(arr, str(path), paper_mm_per_px=25.4 / float(dpi))
    d.notes.insert(0, f"Ảnh {arr.shape[1]}×{arr.shape[0]} px, {dpi:.0f} dpi")
    return d.finish()


_ANG = np.linspace(0, 2 * np.pi, 72, endpoint=False)


_RING_CACHE: dict = {}


def _ring_offsets(radii):
    """Độ lệch (dx, dy) của các điểm trên vòng tròn, cho mọi bán kính r và r±1: mảng (R, 3, A)."""
    key = (int(radii[0]), int(radii[-1]))
    if key not in _RING_CACHE:
        rr = radii[:, None, None] + np.array([-1, 0, 1])[None, :, None]
        _RING_CACHE[key] = (rr * np.cos(_ANG), rr * np.sin(_ANG))
    return _RING_CACHE[key]


def _ring_scores_many(dark, centers, radii):
    """Tỉ lệ điểm tối trên vòng tròn bán kính r quanh nhiều tâm cùng lúc (vector hoá).
    centers: (N, 2) → (N, R): với mỗi r lấy giá trị tốt nhất trong r-1, r, r+1."""
    h, w = dark.shape
    ox, oy = _ring_offsets(radii)
    c = np.asarray(centers, float)
    xs = np.clip(np.rint(c[:, 0, None, None, None] + ox), 0, w - 1).astype(np.intp)
    ys = np.clip(np.rint(c[:, 1, None, None, None] + oy), 0, h - 1).astype(np.intp)
    return dark[ys, xs].mean(axis=3).max(axis=2)


def _ring_scores(dark, cx, cy, radii):
    """Tỉ lệ điểm tối trên từng vòng tròn bán kính r (cho phép lệch ±1 px theo bán kính)."""
    return _ring_scores_many(dark, [(cx, cy)], np.asarray(radii))[0]


_COARSE = np.array([(dx, dy) for dx in range(-4, 5, 2) for dy in range(-4, 5, 2)], float)
_FINE = np.array([(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)], float)


def _refine_rings(dark, x, y, rmin, rmax, need=0.8):
    """Tinh chỉnh tâm một ứng viên Hough rồi tìm mọi vòng tròn khép kín đồng tâm (cột, đá tảng).
    Loại ứng viên giả (chữ, giao điểm nét) vì không có vòng nào đủ kín."""
    radii = np.arange(rmin, rmax + 1)
    cand = _COARSE + (x, y)
    S = _ring_scores_many(dark, cand, radii)
    i = int(S.max(axis=1).argmax())
    if S[i].max() < need - 0.2:                 # không vòng nào gần kín → bỏ sớm
        return []
    cx, cy = cand[i]
    cand = _FINE + (cx, cy)                     # tinh chỉnh 1 px
    S2 = _ring_scores_many(dark, cand, radii)
    j = int(S2.max(axis=1).argmax())
    cx, cy = cand[j]
    s = S2[j]
    rings = []
    for i in range(len(radii)):
        if s[i] >= need and s[i] == s[max(0, i - 2):i + 3].max():
            if not rings or radii[i] - rings[-1][2] > 2:
                rings.append((float(cx), float(cy), float(radii[i])))
    return rings


def read_raster_array(gray: np.ndarray, source: str, paper_mm_per_px: float) -> Drawing2D:
    """Nhận dạng đường tròn (cột) và đoạn thẳng trên ảnh bản vẽ bằng OpenCV."""
    import cv2
    h, w = gray.shape
    d = Drawing2D(source, "raster")
    d.image = gray
    d.paper_mm = paper_mm_per_px
    blur = cv2.medianBlur(gray, 3)
    # bán kính cột trên giấy ~0.8–6 mm (tỉ lệ 1:50–1:200)
    rmin, rmax = max(3, int(0.8 / paper_mm_per_px)), max(8, int(6 / paper_mm_per_px))
    circ = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=rmin * 3, param1=120, param2=28,
                            minRadius=rmin, maxRadius=rmax)
    C = []
    if circ is not None:
        dark = gray < 160
        for x, y, r in np.asarray(circ).reshape(-1, 3):
            for cx, cy, rr in _refine_rings(dark, float(x), float(y), rmin, rmax):
                C.append((cx, float(h - cy), rr))      # trả cả vòng cột và vòng đá tảng (đồng tâm)
    edges = cv2.Canny(blur, 60, 160)
    segs = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=80, minLineLength=max(30, w // 60), maxLineGap=4)
    L = []
    if segs is not None:
        for x1, y1, x2, y2 in np.asarray(segs).reshape(-1, 4):
            L.append((float(x1), float(h - y1), float(x2), float(h - y2)))
    d.circles, d.lines = C, L
    d.notes.append(f"Nhận dạng ảnh: {len(C)} đường tròn, {len(L)} đoạn thẳng (không đọc được chữ trên ảnh)")
    return d


def read_any(path: str | Path, page: int = 0) -> Drawing2D:
    ext = Path(path).suffix.lower()
    if ext in (".dxf", ".dwg"):
        return read_cad(path)
    if ext == ".pdf":
        return read_pdf(path, page)
    if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"):
        return read_image(path)
    raise ValueError(f"Chưa hỗ trợ định dạng {ext} (dùng DXF, DWG, PDF hoặc ảnh)")
