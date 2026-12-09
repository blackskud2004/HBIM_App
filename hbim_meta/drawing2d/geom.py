"""Hình học lưới tam giác (numpy thuần) cho cấu kiện: hộp, trụ, trụ tiện (cột thót), khối quét theo đường
cong (tàu mái, bờ nóc, tàu đao…), lăng trụ đa giác (đầu dư, bẩy, ván gió), tấm lưới (ngói lót).

Mọi hàm trả (V, F): V float (n,3) mm, F int (m,3). `solid_vf` đổi một mô tả khối (dict trong *.hbim3d.json)
thành (V, F) — dùng chung cho xem 3D (PyVista) và ghi IFC (IfcTriangulatedFaceSet).
"""
from __future__ import annotations

import math

import numpy as np


def _u(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.where(n > 1e-12, v / np.where(n > 1e-12, n, 1), v)


def merge(parts):
    parts = [p for p in parts if p is not None and len(p[0])]
    if not parts:
        return np.zeros((0, 3)), np.zeros((0, 3), int)
    V, F, off = [], [], 0
    for v, f in parts:
        V.append(np.asarray(v, float))
        F.append(np.asarray(f, int) + off)
        off += len(v)
    return np.vstack(V), np.vstack(F)


def _quads(a, b, n, closed=True):
    """Dải tam giác nối hai vòng chỉ số a[i], b[i] (cùng độ dài n)."""
    f = []
    m = n if closed else n - 1
    for i in range(m):
        j = (i + 1) % n
        f.append((a[i], a[j], b[j]))
        f.append((a[i], b[j], b[i]))
    return f


def box_vf(p0, p1, w, h, wdir):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    a = _u(p1 - p0)
    wd = np.asarray(wdir, float)
    wd = wd - a * wd.dot(a)
    if np.linalg.norm(wd) < 1e-9:
        wd = np.cross(a, (0, 0, 1)) if abs(a[2]) < 0.9 else np.array((1.0, 0, 0))
    wd = _u(wd)
    hd = np.cross(a, wd)
    c = []
    for e in (p0, p1):
        for sw, sh in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            c.append(e + sw * w / 2 * wd + sh * h / 2 * hd)
    q = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    return np.array(c), np.array([t for a_, b_, c_, d_ in q for t in ((a_, b_, c_), (a_, c_, d_))])


def lathe_vf(p0, p1, radii, n=20):
    """Thân tiện quanh trục p0→p1; radii: bán kính tại các trạm cách đều (≥2)."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    a = _u(p1 - p0)
    ref = np.cross(a, (1, 0, 0) if abs(a[0]) < 0.9 else (0, 1, 0))
    e1 = _u(ref)
    e2 = np.cross(a, e1)
    ang = np.linspace(0, 2 * math.pi, n, endpoint=False)
    ring = np.cos(ang)[:, None] * e1 + np.sin(ang)[:, None] * e2
    m = len(radii)
    V, F = [], []
    for i, r in enumerate(radii):
        c = p0 + (p1 - p0) * (i / (m - 1))
        V.extend(c + r * ring)
    for i in range(m - 1):
        F.extend(_quads(list(range(i * n, i * n + n)), list(range((i + 1) * n, (i + 1) * n + n)), n))
    b, t = len(V), len(V) + 1
    V.append(p0)
    V.append(p1)
    for i in range(n):
        j = (i + 1) % n
        F.append((b, j, i))
        F.append((t, (m - 1) * n + i, (m - 1) * n + j))
    return np.array(V), np.array(F)


def cyl_vf(p0, p1, r, n=20):
    return lathe_vf(p0, p1, [r, r], n)


def sweep_vf(path, prof, up=(0, 0, 1), scales=None, cap=True):
    """Quét tiết diện prof (M,2: ngang, đứng) dọc đường path (N,3). Trục ngang ⟂ tiếp tuyến và `up`."""
    P = np.asarray(path, float)
    pr = np.asarray(prof, float)
    N, M = len(P), len(pr)
    if N < 2:
        return None
    T = np.gradient(P, axis=0)
    T = _u(T)
    upv = np.asarray(up, float)
    L = np.cross(upv, T)
    bad = np.linalg.norm(L, axis=1) < 1e-6
    if bad.any():
        L[bad] = np.cross((1.0, 0, 0), T[bad])
    L = _u(L)
    U = np.cross(T, L)
    s = np.ones(N) if scales is None else np.asarray(scales, float)
    V = (P[:, None, :] + s[:, None, None] * (pr[None, :, 0, None] * L[:, None, :] + pr[None, :, 1, None] * U[:, None, :]))
    V = V.reshape(-1, 3)
    F = []
    for i in range(N - 1):
        F.extend(_quads(list(range(i * M, i * M + M)), list(range((i + 1) * M, (i + 1) * M + M)), M))
    V = list(V)
    if cap:
        for i, sgn in ((0, 1), (N - 1, -1)):
            c = len(V)
            V.append(P[i])
            for k in range(M):
                a, b = i * M + k, i * M + (k + 1) % M
                F.append((c, b, a) if sgn > 0 else (c, a, b))
    return np.array(V), np.array(F)



def board_vf(top, bot, thk, up=(0, 0, 1)):
    """Ván đứng cao thay đổi: mép trên top (N,3), mép dưới bot (N,3) cùng trạm; dày thk ngang (⟂ tiếp tuyến, ⟂ up).
    Cùng quy ước vòng tiết diện như sweep_vf (pháp tuyến hướng ra ngoài)."""
    Tp, Bt = np.asarray(top, float), np.asarray(bot, float)
    N = len(Tp)
    T = _u(np.gradient(Tp, axis=0))
    L = _u(np.cross(np.asarray(up, float), T))
    h = thk / 2
    V = np.stack([Bt - L * h, Bt + L * h, Tp + L * h, Tp - L * h], 1).reshape(-1, 3)
    M = 4
    F = []
    for i in range(N - 1):
        F.extend(_quads(list(range(i * M, i * M + M)), list(range((i + 1) * M, (i + 1) * M + M)), M))
    V = list(V)
    for i, sgn in ((0, 1), (N - 1, -1)):
        c = len(V)
        V.append(0.5 * (Tp[i] + Bt[i]))
        for k in range(M):
            a_, b_ = i * M + k, i * M + (k + 1) % M
            F.append((c, b_, a_) if sgn > 0 else (c, a_, b_))
    return np.array(V), np.array(F)

def _area2(poly):
    x, y = poly[:, 0], poly[:, 1]
    return float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def triangulate(poly):
    """Tam giác hoá đa giác đơn (cắt tai). Trả list bộ ba chỉ số."""
    P = np.asarray(poly, float)
    idx = list(range(len(P)))
    if _area2(P) < 0:
        idx.reverse()
    tris = []

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    guard = 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        n = len(idx)
        for k in range(n):
            i0, i1, i2 = idx[(k - 1) % n], idx[k], idx[(k + 1) % n]
            a, b, c = P[i0], P[i1], P[i2]
            if cross(a, b, c) <= 1e-9:
                continue
            ok = True
            for j in idx:
                if j in (i0, i1, i2):
                    continue
                p = P[j]
                if cross(a, b, p) >= 0 and cross(b, c, p) >= 0 and cross(c, a, p) >= 0:
                    ok = False
                    break
            if ok:
                tris.append((i0, i1, i2))
                idx.pop(k)
                break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def prism_vf(poly, origin, ex, ey, thk):
    """Lăng trụ: đa giác poly (K,2) trong mặt phẳng (origin, ex, ey), dày thk theo pháp tuyến ex×ey (đối xứng)."""
    P = np.asarray(poly, float)
    o, ex, ey = np.asarray(origin, float), _u(ex), _u(ey)
    ez = _u(np.cross(ex, ey))
    K = len(P)
    base = o + P[:, 0, None] * ex + P[:, 1, None] * ey
    V = np.vstack([base - ez * thk / 2, base + ez * thk / 2])
    tr = triangulate(P)
    ccw = _area2(P) > 0
    F = []
    for a, b, c in tr:
        F.append((a, c, b))
        F.append((K + a, K + b, K + c))
    for i in range(K):
        j = (i + 1) % K
        if ccw:
            F.extend([(i, j, K + j), (i, K + j, K + i)])
        else:
            F.extend([(i, K + j, j), (i, K + i, K + j)])
    return V, np.array(F)


def grid_slab_vf(top, bot):
    """Tấm lưới kín từ hai lưới điểm (nv,nt,3): mặt trên, mặt dưới và 4 cạnh."""
    top, bot = np.asarray(top, float), np.asarray(bot, float)
    nv, nt = top.shape[:2]
    V = np.vstack([top.reshape(-1, 3), bot.reshape(-1, 3)])
    off = nv * nt
    F = []
    for i in range(nv - 1):
        for j in range(nt - 1):
            a, b, c, d = i * nt + j, i * nt + j + 1, (i + 1) * nt + j + 1, (i + 1) * nt + j
            F += [(a, b, c), (a, c, d), (off + a, off + c, off + b), (off + a, off + d, off + c)]
    ring = [j for j in range(nt)] + [i * nt + nt - 1 for i in range(1, nv)] + \
           [(nv - 1) * nt + j for j in range(nt - 2, -1, -1)] + [i * nt for i in range(nv - 2, 0, -1)]
    F.extend(_quads(ring, [r + off for r in ring], len(ring)))
    return V, np.array(F)


def frustum_vf(c_bot, w_bot, d_bot, w_top, d_top, h, xdir=(1, 0, 0)):
    """Khối vát (đấu, guốc): đáy tâm c_bot, kích thước đáy w×d, đỉnh w_top×d_top, cao h."""
    c = np.asarray(c_bot, float)
    x = _u(np.array([xdir[0], xdir[1], 0.0]))
    y = np.cross((0, 0, 1), x)
    z = np.array((0, 0, 1.0))
    V = []
    for zz, w, d in ((0, w_bot, d_bot), (h * 0.35, w_top, d_top), (h, w_top, d_top)):
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            V.append(c + z * zz + x * sx * w / 2 + y * sy * d / 2)
    F = [(0, 2, 1), (0, 3, 2), (8, 9, 10), (8, 10, 11)]
    F += _quads([0, 1, 2, 3], [4, 5, 6, 7], 4) + _quads([4, 5, 6, 7], [8, 9, 10, 11], 4)
    return np.array(V), np.array(F)


def section_ring(w, h, bulge=0.0, round_r=0.0, n_side=6, pitch=0.0):
    """Vòng tiết diện cấu kiện gỗ (toạ độ: ngang, đứng; mặt trên ở 0, đáy ở -h), đi ngược chiều kim đồng hồ.
    bulge: độ phồng "vỏ măng" hai má (mm, lõi rộng w - 2·bulge ở mép trên/dưới, giữa má rộng w);
    round_r: lượn tròn hai cạnh đáy; pitch: chiều cao vát hai mái ở đỉnh (thượng lương)."""
    a = w / 2.0
    core = a - bulge
    pts = []
    # đáy: trái → phải (lượn tròn hai góc đáy)
    if round_r > 0:
        r = min(round_r, core, h / 2)
        for t in np.linspace(math.pi, 1.5 * math.pi, 4):
            pts.append((-core + r + r * math.cos(t), -h + r + r * math.sin(t)))
        for t in np.linspace(1.5 * math.pi, 2 * math.pi, 4):
            pts.append((core - r + r * math.cos(t), -h + r + r * math.sin(t)))
    else:
        pts += [(-core, -h), (core, -h)]
    # má phải: từ đáy lên đỉnh, phồng ra giữa (cung parabol)
    for t in np.linspace(0, 1, n_side + 2)[1:-1]:
        pts.append((core + bulge * 4 * t * (1 - t), -h + h * t))
    if pitch > 0:
        pts += [(core, -pitch), (0.0, 0.0), (-core, -pitch)]
    else:
        pts += [(core, 0.0), (-core, 0.0)]
    for t in np.linspace(1, 0, n_side + 2)[1:-1]:
        pts.append((-core - bulge * 4 * t * (1 - t), -h + h * t))
    return np.array(pts, float)


def member_vf(origin, ex, ey, stations, w, bulge=0.0, round_r=0.0, pitch=0.0, widths=None):
    """Cấu kiện gỗ dài: trục s dọc ex, mặt phẳng đứng (ex, ey); stations = [(s, z_trên, z_dưới)] theo ey.
    Tiết diện vỏ măng co giãn theo chiều cao tại từng trạm (đầu cuốn, bụng cong, đầu vểnh…)."""
    o, ex, ey = np.asarray(origin, float), _u(ex), _u(ey)
    ez = _u(np.cross(ex, ey))
    st = np.asarray(stations, float)
    ring0 = None
    V, F = [], []
    for i, (s, zt, zb) in enumerate(st):
        h = max(zt - zb, 1.0)
        ww = w if widths is None else widths[i]
        ring = section_ring(ww, h, min(bulge, 0.25 * ww), min(round_r, 0.3 * h), pitch=min(pitch, 0.4 * h))
        if ring0 is None:
            ring0 = len(ring)
        base = o + ex * s
        for lat, v in ring:
            V.append(base + ez * lat + ey * (zt + v))
    M, N = ring0, len(st)
    for i in range(N - 1):
        F.extend(_quads(list(range(i * M, i * M + M)), list(range((i + 1) * M, (i + 1) * M + M)), M))
    for i, sgn in ((0, 1), (N - 1, -1)):
        c = len(V)
        V.append(np.mean(V[i * M:(i + 1) * M], axis=0))
        for k in range(M):
            a, b = i * M + k, i * M + (k + 1) % M
            F.append((c, a, b) if sgn > 0 else (c, b, a))
    return np.array(V), np.array(F)


def block_vf(center, ex, levels, n_round=0):
    """Khối kê xếp tầng (đấu, guốc, chân tảng): levels = [(z, rộng theo ex, sâu)] từ dưới lên, nối thẳng giữa
    các tầng (cho mặt cong lõm thì thêm nhiều tầng). n_round > 0: tiết diện tròn (rộng = đường kính)."""
    c = np.asarray(center, float)
    x = _u(np.array([ex[0], ex[1], 0.0]))
    y = np.cross((0, 0, 1.0), x)
    V, F = [], []
    if n_round:
        ang = np.linspace(0, 2 * math.pi, n_round, endpoint=False)
        unit = [(math.cos(t) / 2, math.sin(t) / 2) for t in ang]
    else:
        unit = [(-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5)]
    M = len(unit)
    for z, wa, wb in levels:
        for ux, uy in unit:
            V.append(c + x * ux * wa + y * uy * wb + np.array((0, 0, z)))
    N = len(levels)
    for i in range(N - 1):
        F.extend(_quads(list(range(i * M, i * M + M)), list(range((i + 1) * M, (i + 1) * M + M)), M))
    for i, top in ((0, False), (N - 1, True)):
        cidx = len(V)
        V.append(c + np.array((0, 0, levels[i][0])))
        for k in range(M):
            a, b = i * M + k, i * M + (k + 1) % M
            F.append((cidx, a, b) if top else (cidx, b, a))
    return np.array(V), np.array(F)


def apply_xf(V, xf):
    """Biến đổi affine: xf = 12 số (ma trận 3×4 theo hàng)."""
    M = np.asarray(xf, float).reshape(3, 4)
    V = np.asarray(V, float)
    return V @ M[:, :3].T + M[:, 3]


def to_solid(V, F, nd=1):
    V = np.round(np.asarray(V, float), nd)
    return {"t": "mesh", "v": V.ravel().tolist(), "f": np.asarray(F, int).ravel().tolist()}


def clip_vf(V, F, planes):
    """Cắt lưới tam giác, giữ phần thoả mọi mặt phẳng n·p ≥ d (planes = [(n, d), …]). Không vá mặt cắt."""
    V = np.asarray(V, float).reshape(-1, 3)
    F = np.asarray(F, int).reshape(-1, 3)
    for n, d in planes:
        if len(F) == 0:
            break
        dist = V @ np.asarray(n, float) - float(d)
        ins = dist >= 0
        cnt = ins[F].sum(1)
        keep = [F[cnt == 3]]
        newv = []
        base = len(V)

        def cut(i, j):
            t = dist[i] / (dist[i] - dist[j])
            newv.append(V[i] + t * (V[j] - V[i]))
            return base + len(newv) - 1
        extra = []
        for tri in F[(cnt == 1) | (cnt == 2)]:
            k = ins[tri]
            odd = int(np.flatnonzero(k == (k.sum() == 1))[0])     # đỉnh "lẻ": trong (cnt 1) hoặc ngoài (cnt 2)
            a, b, c = tri[odd], tri[(odd + 1) % 3], tri[(odd + 2) % 3]
            ab, ca = cut(a, b), cut(c, a)
            if k.sum() == 1:
                extra.append((a, ab, ca))
            else:
                extra += [(ab, b, c), (ab, c, ca)]
        if newv:
            V = np.vstack([V, np.array(newv)])
        if extra:
            keep.append(np.array(extra, int))
        F = np.vstack(keep) if keep else np.zeros((0, 3), int)
    if len(F):
        used, inv = np.unique(F.ravel(), return_inverse=True)
        V, F = V[used], inv.reshape(-1, 3)
    else:
        V = np.zeros((0, 3))
    return V, F


def clip_regions_vf(V, F, regions):
    """Giữ phần nằm trong HỢP các vùng lồi rời nhau (mỗi vùng = danh sách mặt phẳng cho clip_vf)."""
    return merge([clip_vf(V, F, r) for r in regions])


def clip_spec_vf(V, F, spec):
    """spec: {"planes": [...]} hoặc {"regions": [[...], …]}."""
    if not spec:
        return V, F
    if spec.get("regions"):
        return clip_regions_vf(V, F, spec["regions"])
    return clip_vf(V, F, spec.get("planes", []))


def solid_vf(s, fine=True):
    t = s["t"]
    if t == "mesh":
        return np.array(s["v"], float).reshape(-1, 3), np.array(s["f"], int).reshape(-1, 3)
    if t == "cyl":
        return cyl_vf(s["p0"], s["p1"], s["r"])
    if t == "box":
        return box_vf(s["p0"], s["p1"], s["w"], s["h"], s["wdir"])
    if t == "tiles":
        from .roof import Roof
        V, F = Roof(s["roof"]).tiles_vf(s["patch"], fine=fine)
        if s.get("xf"):                                  # mái phụ (hậu cung…): toạ độ cục bộ → toàn cục
            V = apply_xf(V, s["xf"])
        if s.get("clip"):                                # mái phụ cắt theo khe mái với mái chính
            V, F = clip_spec_vf(V, F, s["clip"])
        return V, F
    raise ValueError(f"Không biết loại khối {t}")
