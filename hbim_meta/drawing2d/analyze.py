"""Phân tích bản vẽ: tỉ lệ / đơn vị, lưới trục và cột, loại cột theo hàng, cao độ → FrameParams.

Nguyên tắc: cái gì đọc được từ bản vẽ thì ghi nguồn "Bản vẽ"; thiếu thì điền theo kiểu thức vì kèo truyền
thống và ghi "Suy đoán". Mọi tham số đều hiện ra cho người dùng sửa trước khi tạo HBIM.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .frame import COL_TYPES, DEFAULT_SLOPE, DRAWN, GUESS, FrameParams
from .reader import Drawing2D

COMMON_SCALES = (100, 50, 200, 75, 150, 20, 25, 250)


@dataclass
class Analysis:
    params: FrameParams
    unit_mm: float
    unit_reason: str
    columns: list = field(default_factory=list)     # (x, y, r, ix, iy) theo đơn vị bản vẽ — để vẽ lên ảnh xem trước
    axes_draw: list = field(default_factory=list)   # toạ độ trục (đơn vị bản vẽ) dọc nhà
    rows_draw: list = field(default_factory=list)
    transposed: bool = False
    elevations: list = field(default_factory=list)  # (mm, Text)
    notes: list = field(default_factory=list)
    ok: bool = True
    score: int = 0                                   # độ tin cậy của mặt bằng = số cột × độ lấp đầy lưới
    fill: float = 0.0                                # số cột / số giao điểm trục
    plan_text: bool = False                          # tiêu đề ghi "MẶT BẰNG" (không phải mặt bằng mái / chi tiết)
    role: str = ""                                   # vai trò tự nhận: Mặt bằng / Mặt cắt / Mặt đứng…
    sources: list = field(default_factory=list)      # bản vẽ đã gộp: [(tên, vai trò)]
    used: dict = field(default_factory=dict)         # bản vẽ thực sự dùng để dựng: {tên: ["Lưới cột", "Cao độ"]}


# ── tiện ích ─────────────────────────────────────────────────────────────────────────────────
def cluster_1d(vals, tol):
    order = np.argsort(vals)
    groups, cur = [], [order[0]] if len(order) else []
    for a, b in zip(order, order[1:]):
        if vals[b] - vals[a] > tol:
            groups.append(cur)
            cur = []
        cur.append(b)
    if cur:
        groups.append(cur)
    return groups


def _components(pts, link):
    """Gom điểm thành cụm liên thông (khoảng cách < link)."""
    n = len(pts)
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for i in range(n):
        d = np.hypot(pts[i + 1:, 0] - pts[i, 0], pts[i + 1:, 1] - pts[i, 1])
        for j in np.nonzero(d < link)[0]:
            ra, rb = find(i), find(i + 1 + j)
            if ra != rb:
                parent[ra] = rb
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def dims_ratio(d: Drawing2D):
    """Tỉ số mm/đơn vị suy ra từ chữ số kích thước đặt cạnh đường kích thước. (tỉ số, số phiếu) hoặc None."""
    if not len(d.lines):
        return None
    L = d.lines
    mid = (L[:, :2] + L[:, 2:]) / 2
    ln = np.hypot(L[:, 2] - L[:, 0], L[:, 3] - L[:, 1])
    horiz = np.abs(L[:, 3] - L[:, 1]) <= np.abs(L[:, 2] - L[:, 0])
    ratios, used = [], 0
    for t in d.texts:
        s = t.s.replace(".", "").replace(",", "").strip()
        if not re.fullmatch(r"\d{3,5}", s):
            continue
        v = float(s)
        if not 200 <= v <= 40000:
            continue
        h = max(t.h, 1e-9)
        dist = np.hypot(mid[:, 0] - t.x, mid[:, 1] - t.y)
        ok = (dist < 2.5 * h) & (ln > 2 * h)
        if not ok.any():
            continue
        used += 1
        cand = np.nonzero(ok)[0]
        # đường kích thước gần chữ nhất (ưu tiên đoạn có trung điểm sát chữ)
        best = cand[np.argsort(dist[cand])[:3]]
        ratios += [v / ln[b] for b in best if ln[b] > 0]
    if len(ratios) < 3:
        return None
    lg = np.log10(ratios)
    hist = Counter(np.round(lg / 0.01).astype(int))
    bin_, votes = max(hist.items(), key=lambda kv: (kv[1] + hist.get(kv[0] - 1, 0) + hist.get(kv[0] + 1, 0)))
    votes = votes + hist.get(bin_ - 1, 0) + hist.get(bin_ + 1, 0)
    sel = [r for r, g in zip(ratios, lg) if abs(g / 0.01 - bin_) <= 1.5]
    if votes < 3 or votes < 0.2 * used:
        return None
    return float(np.median(sel)), int(votes)


def parse_elevations(d: Drawing2D):
    out = []
    for t in d.texts:
        for m in re.finditer(r"(±|\+/-|\+-|\+|-)\s*(\d{1,2})[.,](\d{2,3})(?!\d)", t.s):
            sign = -1 if m.group(1) == "-" else 1
            frac = m.group(3)
            v = sign * (int(m.group(2)) * 1000 + int(frac) * (10 if len(frac) == 2 else 1))
            if -3000 <= v <= 40000:
                out.append((float(v), t))
    return out


# ── lưới cột ─────────────────────────────────────────────────────────────────────────────────
def detect_grid(d: Drawing2D, u: float):
    """Tìm lưới cột với giả thiết u mm / đơn vị. Trả dict hoặc None."""
    cand = []
    for x, y, r in d.circles:
        if 50 <= r * u <= 450:
            cand.append((x, y, r))
    for x, y, w, h in d.rects:
        if 100 <= w * u <= 700:
            cand.append((x, y, (w + h) / 4))
    if len(cand) < 4:
        return None
    a = np.array(cand)
    # gộp đường tròn đồng tâm: nhỏ nhất = cột, lớn nhất = đá tảng
    groups = _components(a[:, :2], 40 / u)
    cols = []
    for g in groups:
        rs = a[g, 2]
        cols.append((a[g, 0].mean(), a[g, 1].mean(), rs.min(), rs.max() if rs.max() > 1.25 * rs.min() else 0.0))
    cols = np.array(cols)
    if len(cols) < 4:
        return None
    # cụm không gian lớn nhất (tách nhiều hình vẽ trên cùng tờ)
    comp = max(_components(cols[:, :2], 9000 / u), key=len)
    cols = cols[comp]
    if len(cols) < 4:
        return None
    tol = 160 / u
    def keep(groups):
        # trục thật có nhiều cột thẳng hàng; cụm chỉ 2 điểm lạc (chữ, ký hiệu) bị loại khi các trục khác dày hơn
        groups = [g for g in groups if len(g) >= 2]
        if not groups:
            return groups
        mx = max(len(g) for g in groups)
        return [g for g in groups if len(g) >= max(2, 0.4 * mx)]
    gx = keep(cluster_1d(cols[:, 0], tol))
    gy = keep(cluster_1d(cols[:, 1], tol))
    # lọc lặp: một trục / hàng chỉ giữ lại nếu đủ nhiều điểm của nó cũng nằm trên một hàng / trục đã giữ
    for _ in range(6):
        sx = {i for g in gx for i in g}
        sy = {i for g in gy for i in g}
        both = sx & sy
        cx = [sum(1 for i in g if i in both) for g in gx]
        cy = [sum(1 for i in g if i in both) for g in gy]
        if not cx or not cy:
            return None
        nx = [g for g, c in zip(gx, cx) if c >= max(2, 0.4 * max(cx))]
        ny = [g for g, c in zip(gy, cy) if c >= max(2, 0.4 * max(cy))]
        if len(nx) == len(gx) and len(ny) == len(gy):
            break
        gx, gy = nx, ny
    if len(gx) < 2 or len(gy) < 2:
        return None
    ax = sorted(float(np.mean(cols[g, 0])) for g in gx)
    ry = sorted(float(np.mean(cols[g, 1])) for g in gy)
    ix_of, iy_of = {}, {}
    for g in gx:
        v = float(np.mean(cols[g, 0]))
        for i in g:
            ix_of[i] = ax.index(v)
    for g in gy:
        v = float(np.mean(cols[g, 1]))
        for i in g:
            iy_of[i] = ry.index(v)
    placed = [(float(c[0]), float(c[1]), float(c[2]), float(c[3]), ix_of[i], iy_of[i])
              for i, c in enumerate(cols) if i in ix_of and i in iy_of]
    sp = np.diff(ax).tolist() + np.diff(ry).tolist()
    bad = sum(1 for s in sp if not 700 <= s * u <= 9000)
    score = len(placed) - 5 * bad
    return {"axes": ax, "rows": ry, "cols": placed, "score": score, "bad": bad}


def complete_raster_grid(d: Drawing2D, g: dict) -> int:
    """Ảnh scan: tại giao điểm trục chưa có cột, tìm vòng tròn ngay tại vị trí dự kiến."""
    from .reader import _refine_rings
    h = d.image.shape[0]
    dark = d.image < 160
    rmin, rmax = max(3, int(0.8 / d.paper_mm)), max(8, int(6 / d.paper_mm))
    have = {(c[4], c[5]) for c in g["cols"]}
    added = 0
    for ix, x in enumerate(g["axes"]):
        for iy, y in enumerate(g["rows"]):
            if (ix, iy) in have:
                continue
            rings = _refine_rings(dark, x, h - y, rmin, rmax)
            if rings:
                cx, cy, r = rings[0]
                pr = rings[-1][2] if len(rings) > 1 and rings[-1][2] > 1.25 * r else 0.0
                g["cols"].append((cx, h - cy, r, pr, ix, iy))
                added += 1
    return added


def _unit_candidates(d: Drawing2D, scale: int | None):
    out = []
    dr = dims_ratio(d)
    if d.unit_mm and d.kind == "dxf":
        out.append((d.unit_mm, "đơn vị khai báo trong DXF"))
    if d.paper_mm:
        if scale:
            out.append((d.paper_mm * scale, f"tỉ lệ 1:{scale} do người dùng nhập"))
        if d.scale_texts:
            s = Counter(d.scale_texts).most_common(1)[0][0]
            out.append((d.paper_mm * s, f"tỉ lệ 1:{s} ghi trên bản vẽ"))
    if dr:
        out.append((dr[0], f"suy từ {dr[1]} chữ số kích thước"))
    if d.paper_mm:
        out += [(d.paper_mm * s, f"giả định tỉ lệ 1:{s}") for s in COMMON_SCALES]
    else:
        out += [(1.0, "giả định đơn vị mm"), (10.0, "giả định đơn vị cm"), (1000.0, "giả định đơn vị m"),
                (25.4, "giả định đơn vị inch")]
    return out, dr


# ── cao độ ───────────────────────────────────────────────────────────────────────────────────
def assign_heights(p: FrameParams, elevs: list[float], notes: list[str]):
    present = [t for t in COL_TYPES if t in p.row_types]
    vals = sorted(set(round(v) for v in elevs))
    lows = [v for v in vals if -300 <= v <= 1200]
    if lows:
        p.floor = float(max(lows))
        p.sources["floor"] = DRAWN
    else:
        p.sources["floor"] = GUESS
    highs = [v for v in vals if v > p.floor + 1500]
    got = {}
    if highs:
        p.ridge = float(highs[-1])
        p.sources["ridge"] = DRAWN
        mids = sorted(highs[:-1], reverse=True)
        for t, v in zip(present, mids):
            got[t] = float(v)
    ys = p.ys()
    dist = {t: min(abs(y) for y, tt in zip(ys, p.row_types) if tt == t) for t in present}
    for t in present:
        if t in got:
            p.heights[t] = got[t]
            p.sources[f"h:{t}"] = DRAWN
    # điền phần thiếu theo độ dốc mái
    slope = DEFAULT_SLOPE
    known = [(dist[t], p.heights[t]) for t in present if t in got]
    if len(known) >= 2:
        (d1, h1), (d2, h2) = sorted(known)[:2]
        if d2 > d1 and h1 > h2:
            slope = (h1 - h2) / (d2 - d1)
    order = sorted(present, key=lambda t: -dist[t])          # từ ngoài vào trong
    for idx, t in enumerate(order):
        if t in got:
            continue
        p.sources[f"h:{t}"] = GUESS
        outer = [tt for tt in order[:idx]]
        inner_known = [tt for tt in order[idx + 1:] if tt in got]
        if outer:
            o = outer[-1]
            p.heights[t] = p.heights[o] + (dist[o] - dist[t]) * slope
        elif inner_known:
            i = inner_known[0]
            p.heights[t] = p.heights[i] - (dist[t] - dist[i]) * slope
        else:
            base = {"Cột hiên": 2700.0, "Cột quân": 3300.0, "Cột cái": 3800.0}[t]
            p.heights[t] = p.floor + base
    for t in present:
        p.heights[t] = float(round(p.heights[t], -1))
    if p.sources.get("ridge") != DRAWN:
        top = max(p.heights[t] for t in present)
        half = dist.get("Cột cái", max(dist.values()) * 0.4) or 1200
        p.ridge = float(round(top + max(half * slope * 1.1, 600) + 300, -1))
        p.sources["ridge"] = GUESS
    if p.ridge <= max(p.heights[t] for t in present) + 300:
        p.ridge = max(p.heights[t] for t in present) + 900
    n_d = sum(1 for k, v in p.sources.items() if (k.startswith("h:") or k in ("ridge", "floor")) and v == DRAWN)
    if elevs:
        notes.append(f"✔ Đọc được {len(vals)} cao độ: {', '.join(f'{v / 1000:+.3f}' for v in vals)} "
                     f"→ dùng {n_d} giá trị (nền, đầu cột, nóc)")
    else:
        notes.append("⚠ Không thấy ký hiệu cao độ (dạng +5.200) → chiều cao cột, nóc dựng theo kiểu thức, cần kiểm tra")


# ── phân tích chính ──────────────────────────────────────────────────────────────────────────
def analyze(d: Drawing2D, scale: int | None = None) -> Analysis:
    notes = list(d.notes)
    cands, dr = _unit_candidates(d, scale)
    best, best_u, best_reason = None, None, None
    trusted = 0
    for i, (u, why) in enumerate(cands):
        g = detect_grid(d, u)
        if not g:
            continue
        is_trusted = not why.startswith("giả định")
        if best is None or g["score"] > best["score"] + (0 if is_trusted else 2):
            best, best_u, best_reason = g, u, why
        if is_trusted and g["score"] >= 6 and g["bad"] == 0:
            break
    p = FrameParams()
    if best is None:
        u = cands[0][0] if cands else 1.0
        notes.append("✘ Không nhận ra lưới cột (cần cột vẽ bằng đường tròn hoặc ô vuông trên mặt bằng). "
                     "Hãy nhập khoảng gian / hàng cột bằng tay rồi bấm Tạo HBIM.")
        a = Analysis(p, u, cands[0][1] if cands else "?", notes=notes, ok=False)
        assign_heights(p, [v for v, _ in parse_elevations(d)], notes)
        a.elevations = parse_elevations(d)
        a.role = detect_role(d, a)
        return a
    u = best_u
    if d.kind == "raster" and d.image is not None:
        added = complete_raster_grid(d, best)
        if added:
            notes.append(f"✔ Dò lại tại các giao điểm trục: tìm thêm {added} cột mà lượt nhận dạng đầu bỏ sót")
    notes.append(f"✔ Tỉ lệ / đơn vị: {u:g} mm thực cho 1 đơn vị bản vẽ ({best_reason})"
                 + (" — ⚠ chỉ là giả định, hãy kiểm tra" if best_reason.startswith("giả định") else ""))
    ax, ry, cols = best["axes"], best["rows"], best["cols"]
    transposed = len(ry) > len(ax)
    if transposed:
        ax, ry = ry, ax
        cols = [(x, y, r, pr, iy, ix) for (x, y, r, pr, ix, iy) in cols]
        notes.append("ℹ Nhà nằm dọc trên bản vẽ → đã xoay để gian chạy theo phương dọc nhà")
    nax, nrw = len(ax), len(ry)
    p.bays = [round((b - a) * u / 10) * 10 for a, b in zip(ax, ax[1:])]
    p.rows = [round((b - a) * u / 10) * 10 for a, b in zip(ry, ry[1:])]
    # loại cột theo khoảng cách tới trục giữa nhà
    centre = (ry[0] + ry[-1]) / 2
    dists = np.array([abs(y - centre) * u for y in ry])
    groups = cluster_1d(dists, 200.0)                  # hàng đối xứng (sai lệch đo ≤ 200 mm) cùng hạng
    groups.sort(key=lambda g: dists[g].mean())
    rank = {i: k for k, g in enumerate(groups) for i in g}
    types = [COL_TYPES[min(rank[j], 2)] for j in range(len(ry))]
    if nrw == 2:
        types = ["Cột cái", "Cột cái"]
    p.row_types = types
    diam = []
    for j in range(nrw):
        rs = [c[2] for c in cols if c[5] == j]
        diam.append(float(round(2 * np.median(rs) * u / 10) * 10) if rs else 300.0)
    p.row_diams = diam
    present = {(c[4], c[5]) for c in cols}
    p.missing = [(i, j) for i in range(nax) for j in range(nrw) if (i, j) not in present]
    plinths = [c[3] for c in cols if c[3] > 0]
    if plinths:
        rr = np.median([c[3] / c[2] for c in cols if c[3] > 0])
        p.plinth_ratio = float(round(rr, 2))
    # chái: gian ngoài cùng hẹp hơn rõ rệt
    if len(p.bays) >= 3:
        inner = np.median(p.bays[1:-1])
        if p.bays[0] < 0.82 * inner and p.bays[-1] < 0.82 * inner:
            p.n_chai = 1
            if len(p.bays) >= 7 and p.bays[1] < 0.82 * np.median(p.bays[2:-2]) and p.bays[-2] < 0.82 * np.median(p.bays[2:-2]):
                p.n_chai = 2
    for k in ("bays", "rows", "row_diams"):
        p.sources[k] = DRAWN
    p.sources["n_chai"] = GUESS
    notes.append(f"✔ Lưới cột: {nax} trục × {nrw} hàng = {len(cols)} cột "
                 f"(thiếu {len(p.missing)} vị trí) — {len(p.bays)} khoảng gian, {p.n_chai} chái mỗi bên (suy đoán)")
    notes.append("✔ Khoảng gian (mm): " + ", ".join(f"{b:.0f}" for b in p.bays))
    notes.append("✔ Khoảng hàng cột (mm): " + ", ".join(f"{r:.0f}" for r in p.rows))
    notes.append("✔ Hàng cột: " + ", ".join(f"{chr(65 + j)} {t} Ø{dm:.0f}" for j, (t, dm) in enumerate(zip(types, diam))))
    if plinths:
        notes.append(f"✔ Có vẽ đá tảng (đường tròn đồng tâm), tỉ lệ đá tảng/cột ≈ {p.plinth_ratio:g}")
    elevs = parse_elevations(d)
    assign_heights(p, [v for v, _ in elevs], notes)
    notes.append("⚠ Vì kèo, câu đầu, xà, hoành, mái dựng theo kiểu thức truyền thống (LOK thấp) — "
                 "cần đối chiếu mặt cắt / hiện trường")
    # độ tin cậy: lưới càng đầy và cột cùng hàng càng cùng cỡ thì càng giống mặt bằng thật
    # (hoa văn, lỗ mộng, bu lông trên bản chi tiết thường lộn xộn về vị trí lẫn kích thước)
    fill = len(present) / max(nax * nrw, 1)
    dup = len(cols) / max(len(present), 1)         # nhiều vòng tròn chung một ô lưới → không phải cột
    by_row: dict = {}
    for c in cols:
        by_row.setdefault(c[5], []).append(c[2])
    same = sum(sum(1 for r in rs if abs(r - float(np.median(rs))) <= 0.15 * float(np.median(rs))) for rs in by_row.values())
    uniform = same / max(len(cols), 1)
    a = Analysis(p, u, best_reason, columns=[(c[0], c[1], c[2], c[4], c[5]) for c in cols],
                 axes_draw=ax, rows_draw=ry, transposed=transposed, elevations=elevs, notes=notes,
                 score=round(len(present) * fill * uniform / dup), fill=fill)
    a.role = detect_role(d, a)
    return a


# ── nhiều bản vẽ ─────────────────────────────────────────────────────────────────────────────
ROLES = ("Tự nhận", "Mặt bằng", "Mặt cắt", "Mặt đứng", "Bỏ qua")


def detect_role(d: Drawing2D, a: Analysis) -> str:
    from ..db import unaccent
    txt = re.sub(r"\s+", " ", " ".join(unaccent(t.s).upper() for t in d.texts))
    detail = "CHI TIET" in txt and "MAT BANG" not in txt
    a.plan_text = "MAT BANG" in txt and "MAT BANG MAI" not in txt
    has_plan = a.ok and a.score >= 6 and a.fill >= 0.6 and not detail
    if detail and not a.plan_text:
        return "Chi tiết"
    kinds = []
    if has_plan or a.plan_text:
        kinds.append("Mặt bằng")
    if "MAT CAT" in txt:
        kinds.append("Mặt cắt")
    if "MAT DUNG" in txt:
        kinds.append("Mặt đứng")
    if not kinds and a.elevations:
        kinds.append("Mặt cắt")
    if not kinds and detail:
        return "Chi tiết"
    return " + ".join(kinds) or "Không rõ"


def merge_analyses(items: list[tuple[str, Analysis, str]]) -> Analysis:
    """Gộp nhiều bản vẽ của cùng một công trình. items: (tên hiển thị, phân tích riêng, vai trò người dùng chọn).
    Lưới cột lấy từ mặt bằng tốt nhất; cao độ gộp từ mọi bản vẽ (mặt cắt, mặt đứng, ghi chú trên mặt bằng)."""
    import copy
    use = [(n, a, r) for n, a, r in items if r != "Bỏ qua"]
    if not use:
        raise ValueError("Chưa có bản vẽ nào để phân tích")
    eff = lambda a, r: a.role if r == "Tự nhận" else r
    plans = [(n, a, r) for n, a, r in use if a.ok and ("Mặt bằng" in eff(a, r))]
    if not plans:
        plans = [(n, a, r) for n, a, r in use if a.ok and r == "Tự nhận"]
    notes = [f"<b>Các bản vẽ ({len(items)}):</b>"]
    if len(items) <= 12:
        for n, a, r in items:
            tag = "bỏ qua" if r == "Bỏ qua" else eff(a, r)
            extra = f", {len(a.columns)} cột" if a.ok else ""
            extra += f", {len(a.elevations)} cao độ" if a.elevations else ""
            notes.append(f"• {n}: {tag}{extra}")
    else:                                               # hồ sơ lớn: gom theo vai trò
        groups: dict = {}
        for n, a, r in items:
            groups.setdefault("Bỏ qua" if r == "Bỏ qua" else eff(a, r), []).append(n)
        for tag, names in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            shown = ", ".join(names[:6]) + (f" … (+{len(names) - 6})" if len(names) > 6 else "")
            notes.append(f"• {tag}: {len(names)} — {shown}")
    if plans:
        # ưu tiên trang có tiêu đề "MẶT BẰNG", rồi tới độ tin cậy lưới (số cột × độ lấp đầy)
        pn, pa, _ = max(plans, key=lambda x: (x[1].plan_text, x[1].score))
        base = copy.deepcopy(pa)
        notes.append(f"✔ Lưới cột lấy từ: {pn}")
        used = {pn: ["Lưới cột"]}
        if len(plans) > 1:
            others = [n for n, a, _ in plans if n != pn]
            notes.append(f"ℹ Mặt bằng khác ({', '.join(others[:8])}{' …' if len(others) > 8 else ''}) không dùng cho lưới"
                         " — chọn bản có tiêu đề mặt bằng và lưới cột đầy đủ nhất")
        notes += [x for x in pa.notes if x.startswith(("✔ Tỉ lệ", "✔ Lưới", "✔ Khoảng", "✔ Hàng", "✔ Có vẽ", "✔ Dò lại", "ℹ Nhà"))]
    else:
        base = copy.deepcopy(use[0][1])
        base.ok = False
        used = {}
        notes.append("✘ Không bản vẽ nào nhận ra lưới cột — hãy nhập tay khoảng gian / hàng cột.")
    p = base.params
    for k in [k for k in p.sources if k.startswith("h:") or k in ("floor", "ridge")]:
        del p.sources[k]
    elevs = []
    by_set: dict = {}
    for n, a, r in use:
        if a.elevations and eff(a, r) != "Chi tiết":     # cao độ trong bản chi tiết không phải cao độ toàn nhà
            elevs += [(v, t) for v, t in a.elevations]
            key = ", ".join(sorted({f'{v / 1000:+.3f}' for v, _ in a.elevations}, key=float))
            by_set.setdefault(key, []).append(n)
            used.setdefault(n, []).append("Cao độ")
    for key, names in by_set.items():
        src = ", ".join(names[:4]) + (f" … (+{len(names) - 4})" if len(names) > 4 else "")
        notes.append(f"  cao độ từ {src}: {key}")
    assign_heights(p, [v for v, _ in elevs], notes)
    notes.append("⚠ Vì kèo, câu đầu, xà, hoành, mái dựng theo kiểu thức truyền thống (LOK thấp) — "
                 "cần đối chiếu mặt cắt / hiện trường")
    base.notes = notes
    base.elevations = base.elevations if plans else elevs
    base.sources = [(n, eff(a, r)) for n, a, r in use]
    base.used = used
    return base
