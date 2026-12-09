"""Hiển thị "chân thực" cho mô hình HBIM: vật liệu thủ tục (vân gỗ, ngói đất nung loang, vữa vôi, đá xanh,
tường vôi, sân gạch), ánh nắng có bóng đổ, nền trời.

Quy chuẩn vật liệu theo skill kiến trúc cổ truyền (adapters/3d.md §4, trang-tri-vat-lieu.md):
- gỗ để mộc hoặc sơn ta nâu, nhám (roughness ≈ 0,8); gỗ lim lâu năm ngả nâu sẫm; không sơn đỏ bóng;
- ngói mũi hài đất nung đỏ nâu, loang nhẹ, không men;
- bờ nóc, đầu đao đắp vữa vôi, xám ngà có vệt ố; đá xanh xám xanh hạt mịn; tường vôi trắng ngà có vệt mưa;
- sân đình lát gạch Bát Tràng đỏ nâu, mạch rêu.
Đây chỉ là cách hiển thị: không đổi hình học hay số liệu của cấu kiện.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

# ── nhóm vật liệu ──────────────────────────────────────────────────────────────────────────
WOOD_TYPES = {"Cột cái", "Cột quân", "Cột hiên", "Câu đầu", "Kèo", "Trụ trốn", "Xà nách", "Xà thượng", "Xà dọc",
              "Thượng lương", "Hoành", "Kẻ", "Bẩy", "Đấu", "Đầu dư", "Con chồng", "Rui", "Tàu mái", "Ván gió",
              "Lá gió", "Xà đai", "Cổ diêm", "Cột trốn", "Xà lòng", "Cọc báng", "Ván dong", "Quá giang", "Cột",
              "Xà", "Sàn gỗ", "Cửa", "Vách"}


def material_key(ctype: str, mat: str = "", name: str = "") -> str:
    m = (mat or "").lower()
    if ctype == "Ngói":
        return "tile_under" if ("lót" in m or "gạch màn" in name.lower()) else "tile"
    if ctype in ("Bờ nóc", "Đầu đao"):
        return "mortar"
    if ctype in ("Đá tảng", "Bó nền") or "đá" in m:
        return "stone"
    if ctype in ("Tường hồi", "Tường bao") or "vữa" in m or "gạch" in m:
        return "plaster"
    if "mít" in m or "xoan" in m:
        return "wood_light"
    if ctype in WOOD_TYPES or "gỗ" in m:
        return "wood"
    return "wood"


# phản xạ: (ambient, diffuse, specular, specular_power); gỗ nhám, ngói không men
LIGHTING = {"wood": (0.32, 0.78, 0.06, 12), "wood_light": (0.32, 0.78, 0.06, 12), "tile": (0.30, 0.80, 0.04, 8),
            "tile_under": (0.32, 0.75, 0.02, 6), "mortar": (0.34, 0.75, 0.03, 6), "stone": (0.30, 0.78, 0.08, 18),
            "plaster": (0.36, 0.72, 0.02, 4), "ground": (0.34, 0.74, 0.03, 6), "field": (0.36, 0.7, 0.0, 4)}


# ── nhiễu tuần hoàn (lặp liền mạch) ─────────────────────────────────────────────────────────
def _noise(n, cells, seed):
    """Nhiễu giá trị tuần hoàn n×n từ lưới cells×cells, nội suy cosin."""
    rng = np.random.default_rng(seed)
    g = rng.random((cells, cells))
    t = np.arange(n) * cells / n
    i0 = np.floor(t).astype(int)
    f = t - i0
    f = (1 - np.cos(f * np.pi)) / 2
    i1 = (i0 + 1) % cells
    a = g[i0][:, i0] * (1 - f)[None, :] + g[i0][:, i1] * f[None, :]
    b = g[i1][:, i0] * (1 - f)[None, :] + g[i1][:, i1] * f[None, :]
    return a * (1 - f)[:, None] + b * f[:, None]


def _fbm(n, base, octaves, seed, aniso=(1, 1)):
    out = np.zeros((n, n))
    amp, tot = 1.0, 0.0
    for o in range(octaves):
        cy, cx = max(1, int(base * aniso[0] * 2 ** o)), max(1, int(base * aniso[1] * 2 ** o))
        rng = np.random.default_rng(seed + o)
        g = rng.random((cy, cx))
        ty, tx = np.arange(n) * cy / n, np.arange(n) * cx / n
        y0, x0 = np.floor(ty).astype(int), np.floor(tx).astype(int)
        fy, fx = (1 - np.cos((ty - y0) * np.pi)) / 2, (1 - np.cos((tx - x0) * np.pi)) / 2
        y1, x1 = (y0 + 1) % cy, (x0 + 1) % cx
        a = g[y0][:, x0] * (1 - fx) + g[y0][:, x1] * fx
        b = g[y1][:, x0] * (1 - fx) + g[y1][:, x1] * fx
        out += amp * (a * (1 - fy)[:, None] + b * fy[:, None])
        tot += amp
        amp *= 0.5
    return out / tot


def _rgb(*hexes):
    return [np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float) for h in hexes]


def _mix(c0, c1, t):
    t = np.clip(t, 0, 1)[..., None]
    return c0 * (1 - t) + c1 * t


@lru_cache(maxsize=None)
def texture_image(key: str, n: int = 512) -> np.ndarray:
    """Ảnh RGB uint8 n×n lặp liền mạch. Trục 0 (hàng, v) = ngang thớ; trục 1 (cột, u) = dọc thớ."""
    if key in ("wood", "wood_light"):
        dark, mid, light = _rgb("#3e2818", "#5e3f28", "#80583a") if key == "wood" else _rgb("#6b4a2e", "#8f6a45", "#b08a5e")
        warp = _fbm(n, 2, 4, 11, aniso=(1, 0.5))
        v = np.arange(n)[:, None] / n
        rings = np.sin((v * 6 + warp * 2.4) * 2 * np.pi) * 0.5 + 0.5          # vân thớ chạy dọc trục u
        fine = _fbm(n, 24, 3, 21, aniso=(4, 0.25))                              # thớ mảnh
        blot = _fbm(n, 3, 4, 31)                                                # mảng sẫm / ố theo thời gian
        t = 0.30 * rings ** 2.0 + 0.30 * fine + 0.30
        img = _mix(dark, mid, t)
        img = _mix(img, light, (fine - 0.66) * 1.6)
        img *= (0.82 + 0.3 * blot)[..., None]
    elif key in ("tile", "tile_under"):
        c0, c1, c2 = _rgb("#5e3326", "#7a4433", "#8a5a46") if key == "tile" else _rgb("#7a4636", "#8e5643", "#a06a55")
        big = _fbm(n, 3, 5, 41)
        fine = _fbm(n, 40, 2, 51)
        img = _mix(c0, c1, big * 1.3 - 0.1)
        img = _mix(img, c2, (fine - 0.6) * 1.2)
        moss = np.clip((_fbm(n, 4, 5, 61) - 0.6) * 3, 0, 1)                   # rêu, ố đen ở vùng ẩm
        img = _mix(img, _rgb("#3f3d2e")[0], moss * 0.6)
        img *= (0.95 + 0.1 * fine)[..., None]
    elif key == "mortar":
        c0, c1 = _rgb("#7f7a70", "#aaa396")
        big = _fbm(n, 3, 5, 71)
        img = _mix(c0, c1, big * 1.4 - 0.2)
        streak = _fbm(n, 2, 4, 81, aniso=(0.4, 6))                              # vệt ố chảy dọc
        img = _mix(img, _rgb("#3f3e38")[0], np.clip((streak - 0.55) * 2.5, 0, 0.7))
    elif key == "stone":
        c0, c1 = _rgb("#5d6562", "#7d8582")
        img = _mix(c0, c1, _fbm(n, 6, 5, 91))
        img *= (0.92 + 0.16 * _fbm(n, 60, 2, 101))[..., None]
    elif key == "plaster":
        c0, c1 = _rgb("#cfc5ae", "#ddd5c2")
        img = _mix(c0, c1, _fbm(n, 4, 5, 111) * 1.3 - 0.1)
        rain = _fbm(n, 2, 4, 121, aniso=(0.35, 8))                              # vệt mưa chảy từ trên xuống
        img = _mix(img, _rgb("#8f8774")[0], np.clip((rain - 0.6) * 1.6, 0, 0.35))
    elif key == "ground":                                                       # gạch Bát Tràng lát hàng, mạch so le
        c0, c1, jc = _rgb("#6a4a3e", "#7a5a4b", "#5a5548")
        rows, cols = 8, 4                                                       # mỗi ô ảnh: 8 hàng × 4 viên
        y = np.arange(n)[:, None] / n * rows
        x = np.arange(n)[None, :] / n * cols + 0.5 * (np.floor(y) % 2)
        jy, jx = np.abs(y - np.round(y)), np.abs(x - np.round(x))
        joint = np.clip(1 - np.minimum(jy * rows * 2.2, jx * cols * 4.4 / 2), 0, 1)
        rng = np.random.default_rng(131)
        tone = rng.random((rows, cols + 1))[np.floor(y).astype(int) % rows, np.floor(x).astype(int) % (cols + 1)]
        img = _mix(c0, c1, tone * 0.45 + _fbm(n, 6, 4, 141) * 0.6 - 0.05)
        img = _mix(img, jc, joint * 0.7)
        img = _mix(img, _rgb("#55583a")[0], np.clip((_fbm(n, 4, 4, 151) - 0.65) * 3, 0, 0.45))
    elif key == "field":                                                        # bãi cỏ, đất quanh sân
        c0, c1, c2 = _rgb("#55613a", "#6f7a45", "#7c6d4c")
        img = _mix(c0, c1, _fbm(n, 4, 5, 161) * 1.3 - 0.1)
        img = _mix(img, c2, np.clip((_fbm(n, 3, 4, 171) - 0.55) * 2.5, 0, 0.8))
        img *= (0.9 + 0.2 * _fbm(n, 48, 2, 181))[..., None]
    else:
        img = np.full((n, n, 3), 128.0)
    return np.clip(img, 0, 255).astype(np.uint8)


@lru_cache(maxsize=None)
def texture(key: str):
    import pyvista as pv
    t = pv.Texture(texture_image(key))
    t.repeat = True
    t.interpolate = True
    t.mipmap = True
    return t


# kích thước một ô ảnh ngoài thực tế (mm): (dọc thớ / theo u, ngang thớ / theo v)
SCALE = {"wood": (2400.0, 420.0), "wood_light": (2400.0, 420.0), "tile": (7000.0, 7000.0),
         "tile_under": (2600.0, 2600.0), "mortar": (2500.0, 1200.0), "stone": (1600.0, 1600.0),
         "plaster": (3500.0, 3500.0), "ground": (2400.0, 2400.0), "field": (9000.0, 9000.0)}


def apply_tcoords(mesh, key: str):
    """Gán toạ độ ảnh: gỗ theo trục chính của cấu kiện (vân chạy dọc thớ); vật liệu khác chiếu theo mặt."""
    P = np.asarray(mesh.points, float)
    if len(P) == 0:
        return mesh
    su, sv = SCALE.get(key, (2000.0, 2000.0))
    if key in ("wood", "wood_light"):
        c = P.mean(0)
        Q = P - c
        try:
            _, _, vt = np.linalg.svd(Q[:: max(1, len(Q) // 600)], full_matrices=False)
            a, b, cc = vt[0], vt[1], vt[2]
        except np.linalg.LinAlgError:
            a, b, cc = np.eye(3)
        u = Q @ a / su
        ang = np.arctan2(Q @ cc, Q @ b)                                          # quấn quanh trục: vân liền khi tiện tròn
        r = np.hypot(Q @ b, Q @ cc)
        v = (ang / (2 * np.pi)) * max(r.max(), 1.0) * 2 * np.pi / sv
        off = (hash(round(float(c.sum()), 0)) % 997) / 997.0                    # mỗi cây gỗ một đoạn vân khác
        tc = np.c_[u + off * 7.3, v + off * 3.1]
    elif key in ("plaster", "mortar", "stone"):
        n = mesh.point_normals if mesh.n_points else None
        horiz = np.abs(n[:, 2]) > 0.7 if n is not None else np.zeros(len(P), bool)
        u = np.where(horiz, P[:, 0], P[:, 0] + P[:, 1]) / su
        v = np.where(horiz, P[:, 1], P[:, 2]) / sv
        tc = np.c_[u, v]
    else:
        tc = np.c_[(P[:, 0] + 0.35 * P[:, 2]) / su, (P[:, 1] + 0.35 * P[:, 2]) / sv]
    mesh.active_texture_coordinates = tc.astype(np.float32)
    return mesh


def prepare(mesh, key: str):
    """Pháp tuyến (cột tròn mịn, cạnh hộp vẫn sắc) + toạ độ ảnh. Trả về lưới mới."""
    try:
        m = mesh.compute_normals(split_vertices=True, feature_angle=32, auto_orient_normals=False,
                                 consistent_normals=False)
    except Exception:
        m = mesh
    return apply_tcoords(m, key)


def mesh_kwargs(key: str) -> dict:
    a, d, s, sp = LIGHTING.get(key, LIGHTING["wood"])
    return dict(texture=texture(key), ambient=a, diffuse=d, specular=s, specular_power=sp, smooth_shading=True)


# ── cảnh: trời, nắng, bóng, sân ─────────────────────────────────────────────────────────────
SUN = np.array([-0.55, -1.0, 1.25]) / np.linalg.norm([-0.55, -1.0, 1.25])   # hướng tới mặt trời (nam – đông nam)


def shadow_mask(meshes, z, rect, res=2048, blur=2.5):
    """Bóng nắng trên mặt phẳng ngang cao độ z trong khung rect=(x0, y0, x1, y1): chiếu từng khối theo hướng
    nắng, lấy bao lồi rồi tô. Trả về ảnh xám (0..1), hàng đầu ứng với y0."""
    from PIL import Image, ImageDraw, ImageFilter
    from scipy.spatial import ConvexHull
    x0, y0, x1, y1 = rect
    sx = res / max(x1 - x0, 1.0)
    W, H = res, max(2, int(round((y1 - y0) * sx)))
    img = Image.new("L", (W, H), 0)
    dr = ImageDraw.Draw(img)
    for m in meshes:
        P = np.asarray(m.points, float)
        P = P[P[:, 2] > z + 1.0]
        if len(P) < 3:
            continue
        if len(P) > 4000:
            P = P[:: len(P) // 4000 + 1]
        t = (P[:, 2] - z) / SUN[2]
        Q = P[:, :2] - SUN[:2] * t[:, None]
        Q = np.c_[(Q[:, 0] - x0) * sx, (Q[:, 1] - y0) * sx]
        if np.ptp(Q[:, 0]) < 0.5 and np.ptp(Q[:, 1]) < 0.5:
            continue
        try:
            hq = Q[ConvexHull(Q).vertices]
        except Exception:
            continue
        dr.polygon([tuple(v) for v in hq], fill=255)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    return np.asarray(img, float) / 255.0


def _overlay(pl, mask, z, rect, name, strength=0.55):
    import pyvista as pv
    x0, y0, x1, y1 = rect
    rgba = np.zeros(mask.shape + (4,), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 24, 20, 28
    rgba[..., 3] = (np.clip(mask, 0, 1) * 255 * strength).astype(np.uint8)
    tex = pv.Texture(rgba[::-1].copy())                                   # ảnh: hàng 0 ở trên → lật theo v
    g = pv.Plane(center=((x0 + x1) / 2, (y0 + y1) / 2, z), direction=(0, 0, 1), i_size=x1 - x0, j_size=y1 - y0,
                 i_resolution=1, j_resolution=1)
    P = np.asarray(g.points)
    g.active_texture_coordinates = np.c_[(P[:, 0] - x0) / (x1 - x0), (P[:, 1] - y0) / (y1 - y0)].astype(np.float32)
    act = pl.add_mesh(g, texture=tex, opacity=0.999, lighting=False, pickable=False, name=name)
    act.SetUseBounds(False)
    return act


_MASKS: dict = {}


def _mask_cached(cache_key, occ, z, rect, **kw):
    k = (cache_key, round(z, 1), tuple(round(v, 1) for v in rect))
    if cache_key is None or k not in _MASKS:
        m = shadow_mask(occ, z, rect, **kw)
        if cache_key is None:
            return m
        if len(_MASKS) > 24:
            _MASKS.clear()
        _MASKS[k] = m
    return _MASKS[k]


def setup_scene(pl, bounds=None, occluders=(), floors=(), cache_key=None, fxaa=False):
    """Trời, nắng xiên (mặt trước là −Y), ánh trời, ánh hắt; sân gạch + bãi cỏ; bóng nắng trên sân và mặt nền.
    occluders: lưới các cấu kiện (đổ bóng); floors: [(x0, y0, x1, y1, z_mặt_nền)] các khối nền nhận bóng."""
    import pyvista as pv
    pl.set_background("#e9e4d8", top="#a9c1d6")
    pl.remove_all_lights()
    if bounds is not None:
        lo, hi = bounds
        c = np.array([(lo[i] + hi[i]) / 2 for i in range(3)])
        ext = max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
    else:
        lo, c, ext = (0, 0, 0), np.zeros(3), 1.0

    def light(direction, intensity, color):
        L = pv.Light(light_type="scene light", positional=False, intensity=intensity, color=color)
        d = np.asarray(direction, float)
        L.position = tuple(c + d / np.linalg.norm(d) * 2.5 * ext)
        L.focal_point = tuple(c)
        pl.add_light(L)
    light(SUN, 1.05, "#fff1d6")                                         # nắng
    light((0.6, 0.8, 0.9), 0.30, "#cfdcec")                            # ánh trời
    light((0.2, -0.3, -1.0), 0.28, "#d9b48c")                          # ánh hắt từ sân gạch lên dưới hiên
    light((-0.3, -1.0, 0.2), 0.16, "#ffffff")                          # phụ sáng mặt trước
    if bounds is not None:
        gx0, gx1 = c[0] - 1.15 * ext, c[0] + 1.15 * ext
        gy0, gy1 = c[1] - 0.2 * ext - 1.0 * ext, c[1] - 0.2 * ext + 0.95 * ext
        for key, rect, dz, name in (("ground", (gx0, gy0, gx1, gy1), 2.0, "san_gach"),
                                    ("field", (c[0] - 30 * ext, c[1] - 30 * ext, c[0] + 30 * ext, c[1] + 30 * ext), 12.0, "bai_co")):
            x0, y0, x1, y1 = rect
            g = pv.Plane(center=((x0 + x1) / 2, (y0 + y1) / 2, lo[2] - dz), direction=(0, 0, 1), i_size=x1 - x0,
                         j_size=y1 - y0, i_resolution=1, j_resolution=1)
            P = np.asarray(g.points)
            g.active_texture_coordinates = np.c_[P[:, 0] / SCALE[key][0], P[:, 1] / SCALE[key][1]].astype(np.float32)
            a, d, s, sp = LIGHTING[key]
            act = pl.add_mesh(g, texture=texture(key), ambient=a, diffuse=d, specular=s, specular_power=sp,
                              pickable=False, name=name)
            if key == "field":
                act.SetUseBounds(False)
        occ = list(occluders)
        if occ:
            # bóng trên sân: khung vừa đủ chứa bóng (bóng dài ≈ chiều cao · |SUN_xy| / SUN_z)
            reach = (hi[2] - lo[2]) * np.linalg.norm(SUN[:2]) / SUN[2]
            rect = (lo[0] - reach - 500, lo[1] - reach - 500, hi[0] + reach + 500, hi[1] + reach + 500)
            _overlay(pl, _mask_cached(cache_key, occ, lo[2] - 2, rect), lo[2] + 1.0, rect, "bong_san")
            for i, (x0, y0, x1, y1, zf) in enumerate(floors):
                rect = (x0, y0, x1, y1)
                res = int(np.clip(1600 * (x1 - x0) / max(ext, 1), 512, 2048))
                _overlay(pl, _mask_cached(cache_key, occ, zf, rect, res=res, blur=2.0), zf + 2.0, rect,
                         f"bong_nen_{i}", 0.6)
    if fxaa:                                     # chỉ cho ảnh chụp ngoài màn hình: FXAA làm vỡ cửa sổ OpenGL của Qt
        try:
            pl.enable_anti_aliasing("fxaa")
        except Exception:
            pass
