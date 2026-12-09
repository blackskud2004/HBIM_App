"""Hậu cung nối sau đình (mặt bằng chữ Đinh 丁): ống muống + gian hậu cung.

Kiểu thức (theo hồ sơ Đình Xuân Dục KT-102, CM-01, Đ-101, Đ-103 và mặt bằng bộ vì — phổ biến ở đình Bắc Bộ):
  - ỐNG MUỐNG (chuôi vồ) nối từ hàng cột hiên sau của đình tới gian hậu cung: mái chồng diêm hai tầng, bờ nóc chạy
    dọc theo trục Y (vuông góc nóc đình). Tầng trên đặt trên hai hàng cột (trục 6, 7) — vì kèo câu đầu + trụ trốn;
    giữa hai tầng là cổ diêm (ván / song gỗ) trên hai hàng cột; tầng dưới là hai mái dốc một phía từ chân cổ diêm
    xuống tường bao hai bên. Mái trên và mái dưới đều đâm vào mái sau của đình (khe mái).
  - GIAN HẬU CUNG ở cuối: tường gạch bao bốn phía, tường hồi bít đốc hai đầu; vì kèo đặt dọc theo trục Y trên các trục
    5′, 6, 7, 8′ (cột hàng K, L, M); mái hai dốc, nóc song song nóc đình.
Toạ độ: X dọc đình, Y ngang đình, +Y là phía sau. Mọi cao độ tuyệt đối (mm, cùng hệ với FrameParams.floor).

Tham số (FrameParams.annex — dict; khoá vắng thì lấy mặc định ở ANNEX_DEFAULT):
  attach_row  chỉ số hàng cột của đình nơi ống muống bắt đầu (mặc định: hàng trong cùng có cột ở phía sau)
  conn_rows   các khoảng hàng của ống muống từ hàng gắn (G→I→J→K)
  conn_cols   khoảng cách hai hàng cột ống muống tới tim (± so với tim đình)
  conn_wall   khoảng cách tường bao ống muống tới tim
  rear_rows   các khoảng hàng của gian hậu cung (K→L→M)
  rear_cols   vị trí các trục vì hậu cung so với tim (trục ngoài nằm trong tường hồi)
  conn_ridge, conn_eave_hi, codiem_lo, conn_eave_lo   cao độ mặt mái (đỉnh rui) của ống muống
  rear_ridge, rear_eave                                 cao độ mặt mái gian hậu cung (diềm tại mặt tường)
"""
from __future__ import annotations

import math

import numpy as np

from .geom import box_vf, clip_spec_vf, clip_vf, lathe_vf, merge, prism_vf, solid_vf, to_solid

ANNEX_DEFAULT = dict(
    attach_row=None, conn_rows=[2080.0, 2220.0, 2080.0], conn_cols=1900.0, conn_wall=5100.0,
    rear_rows=[3450.0, 2530.0], rear_cols=[-5300.0, -1900.0, 1900.0, 5300.0],
    conn_ridge=6970.0, conn_eave_hi=5560.0, codiem_lo=4710.0, conn_eave_lo=3300.0,
    rear_ridge=7600.0, rear_eave=5690.0,
    ov_hi=600.0, ov_lo=500.0, ov_rear=450.0, wall_thk=330.0, diam=300.0, rear_diam=320.0,
    conn_name="Ống muống", rear_name="Hậu cung",
    row_labels=["I", "J", "K", "L", "M"], conn_col_labels=["6", "7"], rear_col_labels=["5'", "6", "7", "8'"],
    # hậu cung: nóc giữa nhịp K–L, mái sau kéo dài qua L xuống M (vì nửa VK23–26); None = tự tính
    rear_ridge_off=None, rear_slope=None, ov_front=350.0, rear_wall=None, om_dua=340.0,
    # lưới hoành (khoảng cách, mm): None = chia đều
    om_hoanh_up=None, om_hoanh_lo=None, hc_hoanh_front=None, hc_hoanh_back=None, hc_hoanh_lm=None,
    # kích thước cấu kiện vì (bảng/chi tiết vì VK21–26, Xuân Dục 3)
    vi=None,
)

VI_DEFAULT = dict(
    hoanh=160.0,
    om=dict(qg=(350, 350), tru=(200, 400), dau_tru=(250, 65), cc=(220, 220), dau_cc=(250, 65), cc1_len=None,
            cc2_len=None, cc3_len=660, dau_cb=(500, 250, 50), dep=(400, 220, 70), tl=(220, 250), bay=(200, 200),
            xn=(220, 220), xtt=(160, 140), dau_lo=(250, 100)),
    hc=dict(qg=(300, 300), tru=(200, 400), dau_tru=(250, 65), cc=(220, 220), dau_cc=(250, 65), cc1_len=None,
            cc2_len=None, cc3_len=620, dau_cb=(400, 250, 50), dep=(400, 220, 60), tl=(220, 230), bay=(200, 200),
            ke=(200, 200), van_dong=(270, 70), xn=(240, 240), xtt=(180, 140)),
)


def _grid(v, n, span):
    """Khoảng cách hoành (mm) chuẩn hoá cho đúng nhịp `span`; None → chia đều n khoảng."""
    v = [float(x) for x in (v or [span / n] * n)]
    k = span / sum(v)
    return [x * k for x in v]


def annex_params(p) -> dict | None:
    a = getattr(p, "annex", None)
    if not a:
        return None
    out = dict(ANNEX_DEFAULT)
    out.update(a)
    vi = {"hoanh": VI_DEFAULT["hoanh"], "om": dict(VI_DEFAULT["om"]), "hc": dict(VI_DEFAULT["hc"])}
    for k, v in (a.get("vi") or {}).items():
        if isinstance(v, dict):
            vi[k].update(v)
        else:
            vi[k] = v
    out["vi"] = vi
    return out


def _xf_rot(cx, sgn, cy):
    """Mái có nóc dọc theo Y: x cục bộ (dọc nóc) → Y = cy + x; y cục bộ (ngang nóc) → X = cx + sgn·y."""
    return [0.0, float(sgn), 0.0, float(cx), 1.0, 0.0, 0.0, float(cy), 0.0, 0.0, 1.0, 0.0]


def _xf_shift(dx, dy):
    """Mái có nóc dọc theo X (như nóc đình): chỉ tịnh tiến."""
    return [1.0, 0.0, 0.0, float(dx), 0.0, 1.0, 0.0, float(dy), 0.0, 0.0, 1.0, 0.0]


def build_annex(p, ctx) -> None:
    """Thêm cấu kiện hậu cung vào ctx (add, rel, R mái đình, sp, floor, z_seat, col_radii, plinth, zone indices…)."""
    from .roof import Roof
    A = annex_params(p)
    if A is None:
        return
    add, rel, R, sp = ctx["add"], ctx["rel"], ctx["R"], ctx["sp"]
    GUESS, DRAWN = ctx["GUESS"], ctx["DRAWN"]
    zc, zr = ctx["zone_conn"], ctx["zone_rear"]
    xm = sp["xm"]
    ys = p.ys()
    jat = A["attach_row"] if A["attach_row"] is not None else ctx["attach_row"]
    yG = ys[jat]
    yc = [yG]
    for d in A["conn_rows"]:
        yc.append(yc[-1] + d)                       # G, I, J, K
    yr = [yc[-1]]
    for d in A["rear_rows"]:
        yr.append(yr[-1] + d)                       # K, L, M
    yK, yM = yr[0], yr[-1]
    labs = A["row_labels"]
    ylab = {yc[i + 1]: labs[i] for i in range(len(yc) - 1)}
    ylab.update({yr[i + 1]: labs[len(yc) - 1 + i] for i in range(len(yr) - 1)})
    cc, cw, t = float(A["conn_cols"]), float(A["conn_wall"]), float(A["wall_thk"])
    rx = [float(v) for v in A["rear_cols"]]
    rw = float(A.get("rear_wall") or max(abs(v) for v in rx))     # tường hồi hậu cung (tim tường)
    rui_h, lot_h, tile_h = sp["rui_h"], sp["lot_h"], sp["tile_h"]
    VI = A["vi"]
    hoanh = float(VI["hoanh"])
    Dc, Dr = float(A["diam"]), float(A["rear_diam"])
    src_d = DRAWN + " (mặt bằng KT-102/CM-01: vị trí trục, tường); cao độ đọc trên mặt cắt Đ-103 — " + GUESS.lower()
    floor = p.floor

    # ── mặt mái (đỉnh rui) ─────────────────────────────────────────────────────────────────
    s1 = (A["conn_ridge"] - A["conn_eave_hi"]) / (cc + A["ov_hi"])
    s2 = (A["codiem_lo"] - A["conn_eave_lo"]) / (cw + A["ov_lo"] - cc)
    half_r = (yM - yK) / 2
    yL = yr[1]
    off_r = float(A["rear_ridge_off"] or (yL - yK) / 2)        # nóc hậu cung giữa nhịp K–L (VK23: 1725 sau K)
    y_rr = yK + off_r
    s3 = float(A["rear_slope"] or (A["rear_ridge"] - A["rear_eave"]) / half_r)
    ext_f, ext_r = off_r + A["ov_front"], (yM - y_rr) + A["ov_rear"]      # tầm mái trước / sau tính từ nóc
    kf1, kf2, kf3 = (math.sqrt(1 + v * v) for v in (s1, s2, s3))
    S_up = lambda a: A["conn_ridge"] - s1 * abs(a)
    S_lo = lambda a: A["codiem_lo"] - s2 * (abs(a) - cc)
    S_rr = lambda a: A["rear_ridge"] - s3 * abs(a)
    Hu = lambda a: S_up(a) - rui_h * kf1             # đỉnh hoành (= đáy rui) — đường mái vẽ trên chi tiết vì
    Hl = lambda a: S_lo(a) - rui_h * kf2
    Hr = lambda yy: S_rr(yy - y_rr) - rui_h * kf3
    w_main = lambda z: (sp["S0"] - z) / sp["s"]      # mái sau đình: chỗ cao độ z gặp mái (giữa nhà, không vểnh)
    y_up0 = max(w_main(A["conn_ridge"]), 300.0)
    y_up1 = y_rr - (A["rear_ridge"] - A["conn_ridge"]) / s3
    y_lo0 = max(w_main(A["codiem_lo"]), y_up0)
    y_lo1 = yK - t / 2
    # ── khe mái: mặt phẳng mái sau đình và mái trước hậu cung (mái phụ chỉ giữ phần NẰM TRÊN hai mặt này) ───
    s_m, S0m = sp["s"], sp["S0"]
    zt_m = lot_h * math.sqrt(1 + s_m * s_m) + tile_h + 30      # dày lớp ngói lót + ngói trên đỉnh rui
    zt1, zt2, zt3 = (lot_h * k_ + tile_h + 30 for k_ in (kf1, kf2, kf3))
    PMf, PMt = ((0.0, s_m, 1.0), S0m), ((0.0, s_m, 1.0), S0m + zt_m)
    PHf = ((0.0, -s3, 1.0), A["rear_ridge"] - s3 * y_rr)
    PHt = ((0.0, -s3, 1.0), A["rear_ridge"] - s3 * y_rr + zt3)
    y_hc = lambda z: y_rr - (A["rear_ridge"] - z) / s3        # chỗ cao độ z (đỉnh rui) gặp mái trước hậu cung
    Xo = cc + A["ov_hi"] + 50

    def om_regions(off):
        """Mái trước hậu cung: bỏ phần nằm dưới mái trên ống muống (bốn vùng lồi rời nhau)."""
        R1 = A["conn_ridge"] + off
        return {"regions": [[((-1.0, 0.0, 0.0), -(xm - Xo))], [((1.0, 0.0, 0.0), xm + Xo)],
                            [((1.0, 0.0, 0.0), xm - Xo), ((-1.0, 0.0, 0.0), -xm), ((-s1, 0.0, 1.0), R1 - s1 * xm)],
                            [((1.0, 0.0, 0.0), xm), ((-1.0, 0.0, 0.0), -(xm + Xo)), ((s1, 0.0, 1.0), R1 + s1 * xm)]]}

    def clip_solid(sol, planes, axis=None):
        V, F = clip_vf(*solid_vf(sol), planes)
        ln = float(np.ptp(V @ np.asarray(axis, float))) if (axis is not None and len(V)) else None
        return to_solid(V, F), ln

    def roof_spec(S0, s, X0, Y0):
        return dict(xm=0.0, ug=0.0, yk=0.0, S0=float(S0), s=float(s), sc=float(s), X0=float(X0), Y0=float(Y0),
                    uo=float(X0), wo=float(Y0), lift=0.0, out=0.0, p=4.0, hip=False, dg=0.0, rui_h=rui_h,
                    lot_h=lot_h, tile_h=tile_h, course=sp["course"], tile_w=sp["tile_w"])

    def tiles(key, name, zone, loc, spec, patch, xf, below, clip=None):
        """Ngói lót + ngói mũi hài của một mảng mái phụ (toạ độ cục bộ của Roof → toàn cục qua xf), cắt theo khe mái."""
        from .geom import apply_xf
        RR = Roof(spec)
        Vl, Fl = RR.lot_vf(patch)
        Vl, Fl = clip_spec_vf(apply_xf(Vl, xf), Fl, clip)
        t_ = {"t": "tiles", "roof": spec, "patch": patch, "xf": xf}
        if clip:
            t_["clip"] = clip
        sol = [to_solid(Vl, Fl), t_]
        add(key, "Ngói", name, zone, "Hệ mái", loc, "Ngói mũi hài", GUESS + " (độ dốc theo mặt cắt Đ-103)", sol,
            {"Height": round(2 * tile_h + lot_h)}, ("IfcCovering", "ROOFING"))
        for b in below:
            rel(b, key, "Đỡ / chịu lực", "Lợp")

    def beam(key, ctype, name, zone, loc, p0, p1, h, w, wdir, mat="Gỗ lim", ifc=("IfcMember", "USERDEFINED"), src=None,
             clip=None):
        if mat.startswith("Gỗ") and ctype not in ("Hoành", "Thượng lương", "Rui", "Cổ diêm") and "beam" in ctx:
            sol = [ctx["beam"](p0, p1, w, h)]                 # tiết diện vỏ măng (bảng cấu kiện hậu cung)
        else:
            V, F = box_vf(p0, p1, w, h, wdir)
            sol = [to_solid(V, F)]
        ln = float(np.linalg.norm(np.subtract(p1, p0)))
        if clip:                                              # đầu cấu kiện cắt theo mặt mái chính (khe mái)
            sol[0], ln2 = clip_solid(sol[0], clip, np.subtract(p1, p0) / max(ln, 1e-9))
            ln = ln2 or ln
        add(key, ctype, name, zone, "Liên kết dọc" if ctype in ("Hoành", "Thượng lương", "Xà dọc") else "Khung gỗ",
            loc, mat, src or GUESS, sol, {"Length": round(ln), "Height": round(h), "Width": round(w)}, ifc)

    def column(key, ctype, name, zone, loc, x, y, top, Dm):
        z0 = floor + 0.12 * Dm
        V, F = lathe_vf((x, y, z0), (x, y, top), ctx["col_radii"](Dm), 20)
        add(key, ctype, name, zone, "Khung gỗ", loc, "Gỗ lim", src_d, [to_solid(V, F)],
            {"Diameter": Dm, "Height": round(top - z0)}, ("IfcColumn", "COLUMN"))
        a = 1.52 * Dm
        sol = ctx["plinth"](x, y, floor, z0, Dm, 1.52) if "plinth" in ctx else [
            ctx["box"]((x, y, floor - 0.55 * Dm), (x, y, floor), a, a, (1, 0, 0)),
            ctx["cyl"]((x, y, floor - 1), (x, y, floor + 0.05 * Dm), 0.75 * Dm),
            ctx["cyl"]((x, y, floor + 0.05 * Dm), (x, y, z0), 0.6 * Dm)]
        add("DT-" + key, "Đá tảng", f"Chân tảng {name.split(' ', 2)[-1]}", zone, "Nền móng", loc, "Đá xanh", GUESS,
            sol, {"Width": round(a)}, ("IfcFooting", "PAD_FOOTING"))
        rel("DT-" + key, key, "Đỡ / chịu lực", "Kê tự do (chân cột đặt trên mặt tảng)")
        rel("NEN-HC", "DT-" + key, "Đỡ / chịu lực", "")

    def wall(key, name, zone, loc, poly, origin, ex, ctype="Tường bao"):
        V, F = prism_vf(poly, origin, ex, (0, 0, 1), t)
        add(key, ctype, name, zone, "Tường bao", loc, "Gạch – vữa", src_d, [to_solid(V, F)],
            {"Length": round(max(q[0] for q in poly) - min(q[0] for q in poly)),
             "Height": round(max(q[1] for q in poly) - min(q[1] for q in poly)), "Width": round(t)},
            ("IfcWall", "SOLIDWALL"))
        rel("NEN-HC", key, "Đỡ / chịu lực", "Móng tường")

    # ── nền hậu cung ──────────────────────────────────────────────────────────────────────
    thick = max(floor, 150.0)
    mx = 500.0
    sol = [ctx["box"]((xm - cw - mx, (yG + yK) / 2, floor - thick / 2), (xm + cw + mx, (yG + yK) / 2, floor - thick / 2),
                      yK - yG, thick, (0, 1, 0)),
           ctx["box"]((xm - rw - mx, (yK - t + yM + mx) / 2, floor - thick / 2),
                      (xm + rw + mx, (yK - t + yM + mx) / 2, floor - thick / 2), yM + mx - yK + t, thick, (0, 1, 0))]
    add("NEN-HC", "Bó nền", "Nền và bó nền ống muống, hậu cung", zr, "Nền móng", "Ống muống, hậu cung", "Đá xanh",
        src_d, sol, {"Length": round(yM + mx - yG), "Width": round(2 * (rw + mx))}, ("IfcSlab", "BASESLAB"))
    rel("NEN", "NEN-HC", "Lắp ghép mộng", "Nền hậu cung nối nền đình")

    # ═════ ỐNG MUỐNG ══════════════════════════════════════════════════════════════════════
    cn = A["conn_name"]
    src_v = DRAWN + " (chi tiết vì VK21–VK26, Xuân Dục 3 KT:74–89, TL 1/50)"
    dau_s = ctx["dau"]

    def dau(key, name, zone, loc, c, size, h, xdir, depth=None, ratio=0.8, ctype="Đấu"):
        add(key, ctype, name, zone, "Khung gỗ", loc, "Gỗ lim", src_v, [dau_s(c, size, max(float(h), 20.0), xdir, depth, ratio)],
            {"Width": round(size), "Height": round(h)}, ("IfcMember", "USERDEFINED"))

    def tru(key, name, zone, loc, p0, p1, d):
        add(key, "Trụ trốn", name, zone, "Khung gỗ", loc, "Gỗ lim", src_v, [ctx["cyl"](p0, p1, d / 2)],
            {"Diameter": round(d), "Height": round(float(np.linalg.norm(np.subtract(p1, p0))))}, ("IfcMember", "STRUT"))

    def gia_chieng(tag, zone, loc, P, ux, d1, d2, d3_lo, d3_hi, zQ, D, tl_key=None):
        """Giá chiêng trên quá giang (VK21/23): trụ trốn → đấu → con chồng 2 → đấu → con chồng 1 → đấu cọc báng → dép.
        P(u, z) → điểm toàn cục (u: toạ độ ngang vì, 0 = nóc); ux = hướng u. Trả về khoá CC1, CC2, CC3 (âm, dương)."""
        ccw, cch = D["cc"]
        z_tl = H0 - D["tl"][1]
        z_dep = z_tl - D["dep"][2]
        z_cb = z_dep - D["dau_cb"][2]
        z_c1 = z_cb - cch
        z_c2t = z_c1 - D["dau_cc"][1]
        z_c2 = z_c2t - cch
        z_tt = z_c2 - D["dau_tru"][1]
        h_t = max(z_tt - zQ, 120.0)
        L1 = D["cc1_len"] or 2 * (d1 + 200)
        L2 = D["cc2_len"] or 2 * (d2 + 210)
        dT = min((d2 + d3_lo) / 2 - 150, L2 / 2 - 130)
        wd = (-ux[1], ux[0], 0.0)
        k2 = f"HC-CC2-{tag}"
        for sg, sk in ((-1, "T"), (1, "P")):
            kt, kd = f"HC-TT-{tag}-{sk}", f"HC-DTT-{tag}-{sk}"
            tru(kt, f"Trụ trốn vì {loc}", zone, loc, P(sg * dT, zQ), P(sg * dT, zQ + h_t), D["tru"][0])
            dau(kd, f"Đấu trụ trốn vì {loc}", zone, loc, P(sg * dT, zQ + h_t), D["dau_tru"][0], D["dau_tru"][1], ux)
        beam(k2, "Con chồng", f"Con chồng 2 vì {loc}", zone, loc, P(-L2 / 2, z_c2 + cch / 2), P(L2 / 2, z_c2 + cch / 2),
             cch, ccw, wd, src=src_v)
        for sg, sk in ((-1, "T"), (1, "P")):
            rel(qg_key, f"HC-TT-{tag}-{sk}", "Đỡ / chịu lực", "Mộng ngõng chân trụ")
            rel(f"HC-TT-{tag}-{sk}", f"HC-DTT-{tag}-{sk}", "Đỡ / chịu lực", "Mộng ngõng")
            rel(f"HC-DTT-{tag}-{sk}", k2, "Đỡ / chịu lực", "Kê tự do")
            kd = f"HC-DCC-{tag}-{sk}"
            dau(kd, f"Đấu con chồng 1 vì {loc}", zone, loc, P(sg * (L1 / 2 - 125), z_c2t - D["dau_cc"][1]),
                D["dau_cc"][0], D["dau_cc"][1], ux)
            rel(k2, kd, "Đỡ / chịu lực", "Kê tự do")
        k1 = f"HC-CC1-{tag}"
        beam(k1, "Con chồng", f"Con chồng 1 vì {loc}", zone, loc, P(-L1 / 2, z_c1 + cch / 2), P(L1 / 2, z_c1 + cch / 2),
             cch, ccw, wd, src=src_v)
        for sk in "TP":
            rel(f"HC-DCC-{tag}-{sk}", k1, "Đỡ / chịu lực", "Kê tự do")
        kb, kp = f"HC-DCB-{tag}", f"HC-DEP-{tag}"
        dau(kb, f"Đấu cọc báng vì {loc}", zone, loc, P(0, z_cb), D["dau_cb"][0], D["dau_cb"][2], ux, D["dau_cb"][1], 0.9)
        dau(kp, f"Dép thượng lương vì {loc}", zone, loc, P(0, z_dep), D["dep"][0], D["dep"][2], ux, D["dep"][1], 0.8)
        rel(k1, kb, "Đỡ / chịu lực", "Kê tự do")
        rel(kb, kp, "Đỡ / chịu lực", "Kê tự do")
        k3 = []
        for sg, sk, d3 in ((-1, "T", d3_lo), (1, "P", d3_hi)):
            kd, kc = f"HC-DC3-{tag}-{sk}", f"HC-CC3-{tag}-{sk}"
            dau(kd, f"Đấu con chồng 3 vì {loc}", zone, loc, P(sg * d3, zQ), D["dau_cc"][0], D["dau_cc"][1], ux)
            zc3 = zQ + D["dau_cc"][1]
            beam(kc, "Con chồng", f"Con chồng 3 vì {loc}", zone, loc, P(sg * d3 - D["cc3_len"] / 2, zc3 + cch / 2),
                 P(sg * d3 + D["cc3_len"] / 2, zc3 + cch / 2), cch, ccw, wd, src=src_v)
            rel(qg_key, kd, "Đỡ / chịu lực", "Kê tự do")
            rel(kd, kc, "Đỡ / chịu lực", "Kê tự do")
            k3.append(kc)
        return k1, k2, k3, kp

    Do = VI["om"]
    up = _grid(A["om_hoanh_up"], 4, cc)                 # nóc → hàng cột 6/7
    a_up = [float(v) for v in np.cumsum(up)]            # a1..a4 (a4 = hàng cột)
    lo = _grid(A["om_hoanh_lo"], 5, cw - cc)            # hàng cột → tường
    b_lo = [cc + float(v) for v in np.cumsum(lo)]       # b1..b5 (b5 = đầu tường, xà thế hoành)
    ccw_o, cch_o = Do["cc"]
    zQ_o = Hu(a_up[2]) - hoanh - cch_o - Do["dau_cc"][1]      # đỉnh quá giang: con chồng 3 đỡ hoành 3
    col_top_c = zQ_o - Do["qg"][1]
    z_ep = Hu(cc) - hoanh                               # đáy hoành hàng cột (gác đầu quá giang)
    xh_o = Do["xn"][1]
    zX_o = Hl(cw) + 40                                  # đỉnh xà nách mái dưới (đầu ngoài cắt theo mặt mái)
    vi_rows = yc[1:-1]                                  # I, J (hàng K thuộc gian hậu cung)
    H0 = Hu(0)
    lo_sup = {}                                         # (sgx, i) → [khoá đỡ hoành mái dưới]
    up_sup = {}
    bay_keys = {-1: [], 1: []}
    for y in vi_rows:
        L = ylab[y]
        for sgx, cl in ((-1, A["conn_col_labels"][0]), (1, A["conn_col_labels"][1])):
            column(f"HC-COT-{cl}-{L}", "Cột cái", f"Cột ống muống {cl}-{L}", zc, f"{cn}, trục {cl}-{L}",
                   xm + sgx * cc, y, col_top_c, Dc)
        qg_key = f"HC-CD-{L}"
        e = 0.5 * Dc + 120
        beam(qg_key, "Quá giang", f"Quá giang vì {cn} hàng {L}", zc, f"{cn}, hàng {L}",
             (xm - cc - e, y, zQ_o - Do["qg"][1] / 2), (xm + cc + e, y, zQ_o - Do["qg"][1] / 2), Do["qg"][1], Do["qg"][0],
             (0, 1, 0), ifc=("IfcBeam", "BEAM"), src=src_v)
        for cl in A["conn_col_labels"]:
            rel(f"HC-COT-{cl}-{L}", qg_key, "Đỡ / chịu lực", "Mộng ngõng đầu cột")
        P = lambda u, z, y=y: (xm + u, y, z)
        k1, k2, k3, kp = gia_chieng(L, zc, f"{cn} hàng {L}", P, (1.0, 0.0, 0.0), a_up[0], a_up[1], a_up[2], a_up[2],
                                    zQ_o, Do)
        up_sup.setdefault(0, []).append(kp)
        for sgx, sk in ((-1, "T"), (1, "P")):
            up_sup.setdefault((sgx, 1), []).append(k1)
            up_sup.setdefault((sgx, 2), []).append(k2)
            up_sup.setdefault((sgx, 3), []).append(k3[0 if sgx < 0 else 1])
            up_sup.setdefault((sgx, 4), []).append(qg_key)
        for sgx, cl in ((-1, A["conn_col_labels"][0]), (1, A["conn_col_labels"][1])):
            loc = f"{cn}, trục {cl}-{L}"
            col = f"HC-COT-{cl}-{L}"
            # bẩy đỡ chân mái trên (VK21: bẩy 200×200×750)
            bw, bh = Do["bay"]
            ua, ub = cc - 0.3 * Dc, cc + A["ov_hi"] - 120
            kb = f"HC-BAY-{cl}-{L}"
            beam(kb, "Bẩy", f"Bẩy chân mái trên {cn} {cl}-{L}", zc, loc, (xm + sgx * ua, y, Hu(ua) - hoanh - bh / 2 + 30),
                 (xm + sgx * ub, y, Hu(ub) - hoanh - bh / 2 + 30), bh, bw, (0, 1, 0), src=src_v)
            up_sup.setdefault((sgx, 5), []).append(kb)
            rel(col, kb, "Lắp ghép mộng", "Đuôi bẩy xuyên thân cột")
            bay_keys[sgx].append(kb)
            # xà nách mái dưới: đuôi gác đầu tường, đầu xuyên thân cột; đầu ngoài cắt theo mặt mái (VK21)
            k = f"HC-XN-{cl}-{L}"
            pl = ((-s2 * sgx, 0.0, -1.0), -(Hl(cc) + s2 * (sgx * xm + cc)))
            beam(k, "Xà nách", f"Xà nách mái dưới {cn} {cl}-{L}", zc, loc,
                 (xm + sgx * cc, y, zX_o - xh_o / 2), (xm + sgx * cw, y, zX_o - xh_o / 2), xh_o, Do["xn"][0],
                 (0, 1, 0), ifc=("IfcBeam", "BEAM"), src=src_v, clip=[pl])
            rel(col, k, "Lắp ghép mộng", "Mộng xuyên thân cột")
            # chồng rường mái dưới: con chồng ngoài (đỡ hoành 3), giữa (hoành 2), trong (hoành 1)
            b1, b2, b3, b4 = b_lo[:4]
            nt = 30.0
            co = f"HC-CCL3-{cl}-{L}"
            t3 = Hl(b3) - hoanh + nt
            u0, u1 = b2 - 170, b3 + 170
            beam(co, "Con chồng", f"Con chồng 7 mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * u0, y, t3 - cch_o / 2),
                 (xm + sgx * u1, y, t3 - cch_o / 2), cch_o, ccw_o, (0, 1, 0), src=src_v)
            for i, u in enumerate((u0 + 90, u1 - 90)):
                kd = f"HC-DL3-{cl}-{L}-{i + 1}"
                dau(kd, f"Đấu con chồng mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * u, y, zX_o), Do["dau_lo"][0],
                    t3 - cch_o - zX_o, (1, 0, 0))
                rel(k, kd, "Đỡ / chịu lực", "Kê tự do")
                rel(kd, co, "Đỡ / chịu lực", "Kê tự do")
            cm = f"HC-CCL2-{cl}-{L}"
            t2 = Hl(b2) - hoanh + nt
            beam(cm, "Con chồng", f"Con chồng 6 mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * (cc - 0.3 * Dc), y, t2 - cch_o / 2),
                 (xm + sgx * (b2 + 160), y, t2 - cch_o / 2), cch_o, ccw_o, (0, 1, 0), src=src_v)
            kd = f"HC-DL2-{cl}-{L}"
            dau(kd, f"Đấu con chồng mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * (u0 + 90), y, t3),
                Do["dau_tru"][0], t2 - cch_o - t3, (1, 0, 0))
            rel(co, kd, "Đỡ / chịu lực", "Kê tự do")
            rel(kd, cm, "Đỡ / chịu lực", "Kê tự do")
            rel(col, cm, "Lắp ghép mộng", "Đầu con chồng cắm thân cột")
            ci = f"HC-CCL1-{cl}-{L}"
            t1 = Hl(b1) - hoanh + nt
            beam(ci, "Con chồng", f"Con chồng 5 mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * (cc - 0.3 * Dc), y, t1 - cch_o / 2),
                 (xm + sgx * (b1 + 140), y, t1 - cch_o / 2), cch_o, ccw_o, (0, 1, 0), src=src_v)
            kd = f"HC-DL1-{cl}-{L}"
            dau(kd, f"Đấu trụ trốn mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * (b1 - 50), y, t2),
                Do["dau_tru"][0], t1 - cch_o - t2, (1, 0, 0))
            rel(cm, kd, "Đỡ / chịu lực", "Kê tự do")
            rel(kd, ci, "Đỡ / chịu lực", "Kê tự do")
            rel(col, ci, "Lắp ghép mộng", "Đầu con chồng cắm thân cột")
            kt = f"HC-TRN-{cl}-{L}"                     # đỡ hoành 4 trên lưng xà nách
            h4 = Hl(b4) - hoanh - zX_o
            if h4 >= 130:
                tru(kt, f"Trụ đỡ hoành mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * b4, y, zX_o),
                    (xm + sgx * b4, y, zX_o + h4), Do["tru"][0])
            else:
                dau(kt, f"Đấu đỡ hoành mái dưới {cn} {cl}-{L}", zc, loc, (xm + sgx * b4, y, zX_o), Do["dau_tru"][0], h4,
                    (1, 0, 0))
            rel(k, kt, "Đỡ / chịu lực", "Kê trên lưng xà nách")
            for i, kk in enumerate((col, ci, cm, co, kt, k), 1):
                lo_sup.setdefault((sgx, i), []).append(kk)
    # thượng lương + hoành mái trên (dọc theo Y)
    up_keys = []
    tlw, tlh = Do["tl"]
    a_up5 = a_up + [cc + float(A.get("om_dua", 340))]               # hoành đua trên bẩy (VK21: 340 ngoài tim cột)
    for i, a_ in enumerate([0.0] + [-v for v in a_up5] + a_up5):
        idx = 0 if a_ == 0 else a_up5.index(abs(a_)) + 1
        nm = "Thượng lương" if a_ == 0 else "Hoành"
        ztop = Hu(a_)
        h_, w_ = (tlh, tlw) if a_ == 0 else (hoanh, hoanh)
        k = "HC-TL" if a_ == 0 else f"HC-HO-U{'T' if a_ < 0 else 'P'}{idx}"
        y0, y1 = w_main(ztop + 200), y_hc(ztop) + 200     # dài quá khe mái hai đầu rồi cắt theo mặt mái chính
        beam(k, nm, f"{nm} mái trên {cn}" + ("" if a_ == 0 else (" bên trái" if a_ < 0 else " bên phải")), zc, cn,
             (xm + a_, y0, ztop - h_ / 2), (xm + a_, y1, ztop - h_ / 2), h_, w_, (1, 0, 0), clip=[PMf, PHf], src=src_v)
        up_keys.append(k)
        for sup in up_sup[0] if a_ == 0 else up_sup[(-1 if a_ < 0 else 1, idx)]:
            rel(sup, k, "Đỡ / chịu lực", "Gác lên đầu con chồng / dép / quá giang")
    # mái dưới: hoành hàng cột, b1..b4, xà thế hoành đầu tường
    lo_keys = {-1: [], 1: []}
    xtw, xth = Do["xtt"]
    for sgx in (-1, 1):
        sd = "trái" if sgx < 0 else "phải"
        for i, a_ in enumerate([cc] + b_lo, 1):
            last = i == len(b_lo) + 1
            ztop = Hl(a_)
            h_, w_ = (xth, xtw) if last else (hoanh, hoanh)
            k = f"HC-HO-L{'T' if sgx < 0 else 'P'}{i}"
            y0 = w_main(ztop + 200)
            nm = "Xà thế hoành" if last else "Hoành"
            beam(k, "Hoành", f"{nm} mái dưới {cn} bên {sd}" + (" (hàng cột)" if i == 1 else ""), zc, cn,
                 (xm + sgx * a_, y0, ztop - h_ / 2), (xm + sgx * a_, y_lo1, ztop - h_ / 2), h_, w_,
                 (1, 0, 0), clip=[PMf], src=src_v)
            lo_keys[sgx].append(k)
            for sup in lo_sup[(sgx, min(i, 6))]:
                rel(sup, k, "Đỡ / chịu lực", "Mộng vào thân cột" if i == 1 else "Gác lên đầu con chồng / trụ / xà")
    # cổ diêm: ván / song gỗ trên hai hàng cột, giữa mái dưới và mái trên
    for sgx, cl in ((-1, A["conn_col_labels"][0]), (1, A["conn_col_labels"][1])):
        zb = S_lo(cc) - 20
        ztp = Hu(cc) - hoanh - Do["bay"][1] + 20         # dưới bẩy chân mái trên
        # đoạn 1 chạy từ khe mái đình (mép dưới cắt theo mặt mái sau đình) tới hàng cột đầu tiên
        segs = [(w_main(ztp + 50), yc[1])] + [(yc[i], yc[i + 1]) for i in range(1, len(yc) - 1)]
        for i, (ya, yb) in enumerate(segs, 1):
            k = f"HC-CDM-{cl}-{i}"
            poly = [(ya, zb), (yb, zb), (yb, ztp), (ya, ztp)]
            V, F = prism_vf(poly, (xm + sgx * (cc + 0.5 * Dc), 0, 0), (0, 1, 0), (0, 0, 1), 60)
            if i == 1:
                V, F = clip_vf(V, F, [PMf])
            add(k, "Cổ diêm", f"Cổ diêm {i} trục {cl}", zc, "Trang trí", f"{cn}, trục {cl}", "Gỗ lim", src_d,
                [to_solid(V, F)], {"Length": round(float(np.ptp(V[:, 1]))), "Height": round(ztp - zb), "Width": 60},
                ("IfcPlate", "USERDEFINED"))
            rel(f"HC-HO-L{'T' if sgx < 0 else 'P'}1", k, "Đỡ / chịu lực", "Chân cổ diêm gác trên hoành")
            rel(k, f"HC-HO-U{'T' if sgx < 0 else 'P'}4", "Lắp ghép mộng", "Đầu cổ diêm áp hoành chân mái trên")
    # tường bao hai bên ống muống
    for sgx in (-1, 1):
        k = f"HC-TB-{'T' if sgx < 0 else 'P'}"
        ztop = zX_o - xh_o                               # đầu tường = đáy xà nách (đuôi xà gác tường)
        poly = [(yG, floor), (yK - t / 2, floor), (yK - t / 2, ztop), (yG, ztop)]
        wall(k, f"Tường bao {cn} bên {'trái' if sgx < 0 else 'phải'}", zc, cn, poly, (xm + sgx * cw, 0, 0), (0, 1, 0))
        for y in vi_rows:
            rel(k, f"HC-XN-{A['conn_col_labels'][0 if sgx < 0 else 1]}-{ylab[y]}", "Đỡ / chịu lực", "Đuôi xà gác đầu tường")
        rel(k, f"HC-HO-L{'T' if sgx < 0 else 'P'}{len(b_lo) + 1}", "Đỡ / chịu lực", "Xà thế hoành trên đầu tường")
    # rui (gộp theo mảng) + ngói
    def rui_group(key, name, zone, a0, a1, S, kf_, y0, y1, xdir_sign, clip=None):
        parts = []
        n = max(2, int((y1 - y0) / 260))
        for y in np.linspace(y0 + 60, y1 - 60, n):
            p0 = (xm + xdir_sign * a0, y, S(a0) - rui_h * kf_ / 2)
            p1 = (xm + xdir_sign * a1, y, S(a1) - rui_h * kf_ / 2)
            parts.append(box_vf(p0, p1, 80, rui_h, (0, 1, 0)))
        V, F = merge(parts)
        if clip:
            V, F = clip_vf(V, F, clip)
        add(key, "Rui", name, zone, "Hệ mái", cn if zone == zc else A["rear_name"], "Gỗ lim", GUESS, [to_solid(V, F)],
            {"Width": 80, "Height": round(rui_h)}, ("IfcMember", "RAFTER"))
    for sgx in (-1, 1):
        sd, sk = ("trái", "T") if sgx < 0 else ("phải", "P")
        ya, yb = w_main(A["conn_ridge"] + 200), y_hc(A["conn_ridge"]) + 300
        rui_group(f"HC-RUI-U{sk}", f"Rui mái trên {cn} bên {sd}", zc, 0, cc + A["ov_hi"], S_up, kf1, ya, yb, sgx,
                  clip=[PMf, PHf])
        for k in up_keys:
            if (k == "HC-TL") or k.startswith(f"HC-HO-U{sk}"):
                rel(k, f"HC-RUI-U{sk}", "Đỡ / chịu lực", "Rui gác hoành")
        for k in bay_keys[sgx]:
            rel(k, f"HC-RUI-U{sk}", "Đỡ / chịu lực", "Đầu bẩy đỡ chân rui")
        ya, yb = w_main(A["conn_ridge"] + zt1 + 200), y_hc(A["conn_ridge"]) + 400
        spec = roof_spec(A["conn_ridge"], s1, (yb - ya) / 2, cc + A["ov_hi"])
        tiles(f"HC-MAI-U{sk}", f"Ngói mái trên {cn} bên {sd}", zc, cn, spec, "S",
              _xf_rot(xm, sgx, (ya + yb) / 2), [f"HC-RUI-U{sk}"], clip={"planes": [PMt, PHt]})
        rui_group(f"HC-RUI-L{sk}", f"Rui mái dưới {cn} bên {sd}", zc, cc, cw + A["ov_lo"], S_lo, kf2,
                  w_main(A["codiem_lo"] + 200), y_lo1, sgx, clip=[PMf])
        for k in lo_keys[sgx]:
            rel(k, f"HC-RUI-L{sk}", "Đỡ / chịu lực", "Rui gác hoành")
        ya = w_main(A["codiem_lo"] + zt2 + 200)
        spec = roof_spec(A["codiem_lo"], s2, (y_lo1 - ya) / 2, cw + A["ov_lo"] - cc)
        tiles(f"HC-MAI-L{sk}", f"Ngói mái dưới {cn} bên {sd}", zc, cn, spec, "S",
              _xf_rot(xm + sgx * cc, sgx, (ya + y_lo1) / 2), [f"HC-RUI-L{sk}"], clip={"planes": [PMt]})
    # bờ nóc ống muống
    zb = A["conn_ridge"] + lot_h * kf1 + tile_h
    V, F = box_vf((xm, w_main(zb + 500), zb + 140), (xm, y_hc(zb + 500), zb + 140), 300, 280, (1, 0, 0))
    V, F = clip_vf(V, F, [PMt, PHt])                 # hai đầu bờ nóc chạm mặt ngói mái đình / mái hậu cung
    add("HC-BN-OM", "Bờ nóc", f"Bờ nóc {cn}", zc, "Hệ mái", cn, "Gạch – vữa", GUESS, [to_solid(V, F)],
        {"Length": round(float(np.ptp(V[:, 1]))), "Height": 280}, ("IfcBuildingElementProxy", None))

    def gutter(key, name, pts, below):
        """Máng nước khe mái dọc giao tuyến hai mặt mái."""
        segs = []
        for q0, q1 in zip(pts[:-1], pts[1:]):
            d = np.subtract(q1, q0)
            segs.append(box_vf(q0, q1, 320, 60, (-d[1], d[0], 0.0)))
        V, F = merge(segs)
        add(key, "Khác", name, zc, "Hệ mái", cn, "Gạch – vữa", GUESS + " (máng nước khe mái — chưa khảo sát)",
            [to_solid(V, F)],
            {"Length": round(sum(float(np.linalg.norm(np.subtract(b, a))) for a, b in zip(pts[:-1], pts[1:]))),
             "Width": 320}, ("IfcBuildingElementProxy", None))
        for b in below:
            rel(b, key, "Đỡ / chịu lực", "Máng nằm trong khe hai mái")
    for sgx, sk, sd in ((-1, "T", "trái"), (1, "P", "phải")):
        aa = np.linspace(0, cc + A["ov_hi"], 6)
        gutter(f"HC-MG-U{sk}", f"Máng khe mái trên {cn} – mái đình bên {sd}",
               [(xm + sgx * a, (S0m - S_up(a)) / s_m, S_up(a) + zt1) for a in aa], [f"HC-MAI-U{sk}", "MAI-S"])
        gutter(f"HC-MG-H{sk}", f"Máng khe mái trên {cn} – mái hậu cung bên {sd}",
               [(xm + sgx * a, y_hc(S_up(a)), S_up(a) + zt1) for a in aa], [f"HC-MAI-U{sk}"])
        aa = np.linspace(cc, cw + A["ov_lo"], 6)
        gutter(f"HC-MG-L{sk}", f"Máng khe mái dưới {cn} – mái đình bên {sd}",
               [(xm + sgx * a, (S0m - S_lo(a)) / s_m, S_lo(a) + zt2) for a in aa], [f"HC-MAI-L{sk}", "MAI-S"])
    for sk in "TP":
        rel(f"HC-MAI-U{sk}", "HC-BN-OM", "Đỡ / chịu lực", "Đắp bờ trên ngói")
    for k in up_keys + lo_keys[-1] + lo_keys[1]:
        rel(k, "MAI-S", "Lắp ghép mộng", "Đầu hoành gối vào mái sau đình (khe mái)")

    # ═════ GIAN HẬU CUNG (vì nửa VK23–26: quá giang + giá chiêng nhịp K–L, kẻ + xà nách nhịp L–M) ════════
    hn = A["rear_name"]
    Dh = VI["hc"]
    ccw_h, cch_h = Dh["cc"]
    LK, LL, LM = labs[len(yc) - 2], labs[len(yc) - 1], labs[len(yc)]
    f_ = [float(v) for v in np.cumsum(_grid(A["hc_hoanh_front"], 4, off_r))]          # nóc → K
    b_ = [float(v) for v in np.cumsum(_grid(A["hc_hoanh_back"], 4, yL - y_rr))]      # nóc → L
    m_ = [yL + float(v) for v in np.cumsum(_grid(A["hc_hoanh_lm"], 5, yM - yL))]     # L → M (cuối = M)
    zQ_h = Hr(y_rr - f_[2]) - hoanh - cch_h - Dh["dau_cc"][1]
    col_top_r = zQ_h - Dh["qg"][1]
    H0 = Hr(y_rr)
    kw, kh = Dh["ke"]
    vdh, vdt = Dh["van_dong"]
    # kẻ thẳng song song mái, ván dong dày đều trên lưng; đầu kẻ hạ xuống gác lưng xà nách trước cột M (VK23)
    ke_top = lambda yy: Hr(yy) - hoanh / 2 - vdh
    kfk = kf3
    zXr = Hr(yM) - 100                                             # đỉnh xà nách L–M (sát đường mái tại M)
    yk0 = yL
    yk1 = min(yM - 150, y_rr + (A["rear_ridge"] - rui_h * kf3 - hoanh / 2 - vdh - kh * kfk - zXr) / s3 + 180)
    xhw, xhh = Dh["xn"]
    col_top_m = zXr - xhh
    xtw, xth = Dh["xtt"]
    rr_sup = {}
    bayK = []
    for x_, cl in zip(rx, A["rear_col_labels"]):
        X = xm + x_
        loc = f"{hn}, trục {cl}"
        for y_, L, top in ((yK, LK, col_top_r), (yL, LL, col_top_r), (yM, LM, col_top_m)):
            column(f"HC-COT-{cl}-{L}", "Cột cái" if y_ == yL else "Cột quân", f"Cột hậu cung {cl}-{L}", zr,
                   f"{hn}, trục {cl}-{L}", X, y_, top, Dr)
        qg_key = f"HC-CD-{cl}"
        e = 0.5 * Dr + 100
        beam(qg_key, "Quá giang", f"Quá giang vì {hn} trục {cl}", zr, loc, (X, yK - e, zQ_h - Dh["qg"][1] / 2),
             (X, yL + e, zQ_h - Dh["qg"][1] / 2), Dh["qg"][1], Dh["qg"][0], (1, 0, 0), ifc=("IfcBeam", "BEAM"), src=src_v)
        for L in (LK, LL):
            rel(f"HC-COT-{cl}-{L}", qg_key, "Đỡ / chịu lực", "Mộng ngõng đầu cột")
        P = lambda u, z, X=X: (X, y_rr + u, z)
        k1, k2, k3, kp = gia_chieng(cl, zr, f"{hn} trục {cl}", P, (0.0, 1.0, 0.0), f_[0], f_[1], f_[2], b_[2], zQ_h, Dh)
        for kk, key in ((kp, 0), (k1, ("K", 1)), (k1, ("B", 1)), (k2, ("K", 2)), (k2, ("B", 2)), (k3[0], ("K", 3)),
                        (k3[1], ("B", 3)), (qg_key, ("K", 4)), (qg_key, ("B", 4))):
            rr_sup.setdefault(key, []).append(kk)
        # nhịp L–M: kẻ thẳng + ván dong, xà nách, xà thế hoành đầu cột M
        kk = f"HC-KE-{cl}"
        beam(kk, "Kẻ", f"Kẻ vì {hn} trục {cl}", zr, loc, (X, yk0, ke_top(yk0) - kh * kfk / 2),
             (X, yk1, ke_top(yk1) - kh * kfk / 2), kh, kw, (1, 0, 0), src=src_v,
             clip=[((0.0, 0.0, 1.0), zXr - 5)])                    # đầu kẻ cắt bằng, nằm trên lưng xà nách
        rel(f"HC-COT-{cl}-{LL}", kk, "Lắp ghép mộng", "Đuôi kẻ cắm thân cột")
        kv = f"HC-VD-{cl}"
        ya = yk0 + 0.5 * Dr
        ye = yM - 60
        poly = [(ya, ke_top(ya)), (yk1, ke_top(yk1)), (yk1, zXr), (ye, zXr), (ye, max(Hr(ye) - hoanh / 2, zXr + 30)),
                (ya, Hr(ya) - hoanh / 2)]
        V, F = prism_vf(poly, (X, 0, 0), (0, 1, 0), (0, 0, 1), vdt)
        add(kv, "Ván dong", f"Ván dong trên kẻ {hn} trục {cl}", zr, "Khung gỗ", loc, "Gỗ lim", src_v, [to_solid(V, F)],
            {"Length": round(yk1 - ya), "Height": round(Hr(ya) - ke_top(ya)), "Width": round(vdt)}, ("IfcMember", "USERDEFINED"))
        rel(kk, kv, "Đỡ / chịu lực", "Ván dong kê lưng kẻ")
        kx = f"HC-XNR-{cl}"
        beam(kx, "Xà nách", f"Xà nách {hn} trục {cl} (L–M)", zr, loc, (X, yL, zXr - xhh / 2), (X, yM + 0.5 * Dr, zXr - xhh / 2),
             xhh, xhw, (1, 0, 0), ifc=("IfcBeam", "BEAM"), src=src_v)
        rel(f"HC-COT-{cl}-{LL}", kx, "Lắp ghép mộng", "Mộng xuyên thân cột")
        rel(f"HC-COT-{cl}-{LM}", kx, "Đỡ / chịu lực", "Mộng ngõng đầu cột")
        rel(kx, kk, "Đỡ / chịu lực", "Đầu kẻ gác lưng xà nách")
        gap = Hr(yM) - xth - zXr
        if gap > 20:
            dau(f"HC-DXT-{cl}", f"Đấu kê xà thế hoành {hn} trục {cl}", zr, loc, (X, yM, zXr), 220, gap, (1, 0, 0))
            rel(kx, f"HC-DXT-{cl}", "Đỡ / chịu lực", "Kê tự do")
            rr_sup.setdefault(("M", len(m_)), []).append(f"HC-DXT-{cl}")
        else:
            rr_sup.setdefault(("M", len(m_)), []).append(kx)
        for i in range(1, len(m_)):
            rr_sup.setdefault(("M", i), []).append(kv)
        # bẩy đỡ diềm mái trước ở vì ngoài (ngoài mái trên ống muống — VK25/26)
        if abs(x_) > cc + A["ov_hi"]:
            bw, bh = Dh["bay"]
            ua, ub = yK + 0.3 * Dr, yK - A["ov_front"] + 100
            kb = f"HC-BAYK-{cl}"
            beam(kb, "Bẩy", f"Bẩy diềm mái trước {hn} trục {cl}", zr, loc, (X, ua, Hr(ua) - bh / 2 - 10),
                 (X, ub, Hr(ub) - bh / 2 - 10), bh, bw, (1, 0, 0), src=src_v)
            rel(f"HC-COT-{cl}-{LK}", kb, "Lắp ghép mộng", "Đuôi bẩy xuyên thân cột")
            bayK.append(kb)
    # thượng lương + hoành (dọc theo X, giữa hai tường hồi)
    tlw, tlh = Dh["tl"]
    rows_h = [("TL", y_rr, 0)] + [("K", y_rr - d, i + 1) for i, d in enumerate(f_)] + \
             [("B", y_rr + d, i + 1) for i, d in enumerate(b_)] + [("M", yy, i + 1) for i, yy in enumerate(m_)]
    rr_keys, k_front, k_rear = [], None, None
    for side, yy, i in rows_h:
        ztop = Hr(yy)
        if side == "TL":
            k, nm, h_, w_ = "HC-TL-R", "Thượng lương", tlh, tlw
        elif side == "M" and i == len(m_):
            k, nm, h_, w_ = f"HC-HO-RM{i}", "Xà thế hoành", xth, xtw
        else:
            k, nm, h_, w_ = f"HC-HO-R{side}{i}", "Hoành", hoanh, hoanh
        beam(k, "Thượng lương" if side == "TL" else "Hoành", f"{nm} {hn}", zr, hn, (xm - rw, yy, ztop - h_ / 2),
             (xm + rw, yy, ztop - h_ / 2), h_, w_, (0, 1, 0), src=src_v)
        rr_keys.append(k)
        for sup in rr_sup[0 if side == "TL" else (side, i)]:
            rel(sup, k, "Đỡ / chịu lực", "Gác lên con chồng / dép / quá giang / ván dong")
        if side == "K" and i == len(f_):
            k_front = k
        if side == "M" and i == len(m_):
            k_rear = k
    for sgy, sk, side, ext in ((-1, "K", "trước", ext_f), (1, "M", "sau", ext_r)):
        parts = []
        n = max(2, int(2 * rw / 260))
        for x in np.linspace(xm - rw + 80, xm + rw - 80, n):
            p0 = (x, y_rr, S_rr(0) - rui_h * kf3 / 2)
            p1 = (x, y_rr + sgy * ext, S_rr(ext) - rui_h * kf3 / 2)
            parts.append(box_vf(p0, p1, 80, rui_h, (1, 0, 0)))
        V, F = merge(parts)
        if sgy < 0:
            V, F = clip_spec_vf(V, F, om_regions(0.0))
        add(f"HC-RUI-R{sk}", "Rui", f"Rui mái {side} {hn}", zr, "Hệ mái", hn, "Gỗ lim", GUESS, [to_solid(V, F)],
            {"Width": 80, "Height": round(rui_h)}, ("IfcMember", "RAFTER"))
        for k in rr_keys:
            if k == "HC-TL-R" or (sgy < 0 and k.startswith("HC-HO-RK")) or (sgy > 0 and not k.startswith("HC-HO-RK")):
                rel(k, f"HC-RUI-R{sk}", "Đỡ / chịu lực", "Rui gác hoành")
        if sgy < 0:
            for kb in bayK:
                rel(kb, "HC-RUI-RK", "Đỡ / chịu lực", "Đầu bẩy đỡ chân rui")
        spec = roof_spec(A["rear_ridge"], s3, rw, ext)
        tiles(f"HC-MAI-R{sk}", f"Ngói mái {side} {hn}", zr, hn, spec, "S" if sgy > 0 else "T",
              _xf_shift(xm, y_rr), [f"HC-RUI-R{sk}"], clip=om_regions(zt1) if sgy < 0 else None)
    zb = A["rear_ridge"] + lot_h * kf3 + tile_h
    V, F = box_vf((xm - rw, y_rr, zb + 160), (xm + rw, y_rr, zb + 160), 320, 320, (0, 1, 0))
    add("HC-BN-R", "Bờ nóc", f"Bờ nóc {hn}", zr, "Hệ mái", hn, "Gạch – vữa", GUESS, [to_solid(V, F)],
        {"Length": round(2 * rw), "Height": 320}, ("IfcBuildingElementProxy", None))
    rel("HC-MAI-RK", "HC-BN-R", "Đỡ / chịu lực", "Đắp bờ trên ngói")
    rel("HC-MAI-RM", "HC-BN-R", "Đỡ / chịu lực", "Đắp bờ trên ngói")
    rel("HC-BN-OM", "HC-BN-R", "Lắp ghép mộng", "Bờ nóc ống muống đâm vào mái hậu cung")
    # tường: hồi bít đốc hai đầu (cao hơn mặt ngói, theo mái lệch), tường trước có hai cửa, tường hậu
    zpar = 2 * tile_h + lot_h + 260
    for sgx, sd in ((-1, "trái"), (1, "phải")):
        poly = [(yK - t / 2, floor), (yM + t / 2, floor), (yM + t / 2, S_rr(yM + t / 2 - y_rr) + zpar),
                (y_rr, S_rr(0) + zpar + 120), (yK - t / 2, S_rr(off_r + t / 2) + zpar)]
        wall(f"HC-TH-{'T' if sgx < 0 else 'P'}", f"Tường hồi bít đốc {hn} {sd}", zr, hn, poly, (xm + sgx * rw, 0, 0),
             (0, 1, 0), ctype="Tường hồi")
        for k in rr_keys:
            rel(f"HC-TH-{'T' if sgx < 0 else 'P'}", k, "Lắp ghép mộng", "Đầu hoành gối tường hồi")
    zwK = Hr(yK) - hoanh                                            # tường trước: tới đáy hoành hàng K
    zwM = col_top_m                                                 # tường hậu: tới đáy xà nách L–M
    dw, dh = 1000.0, min(2400.0, zwK - floor - 300)
    xa, xb = xm - rw + t / 2, xm + rw - t / 2
    d1 = (xm + (rx[0] + rx[1]) / 2, xm + (rx[2] + rx[3]) / 2)       # cửa giữa gian 5′–6 và 7–8′
    poly = [(xa, floor), (d1[0] - dw / 2, floor), (d1[0] - dw / 2, floor + dh), (d1[0] + dw / 2, floor + dh),
            (d1[0] + dw / 2, floor), (d1[1] - dw / 2, floor), (d1[1] - dw / 2, floor + dh), (d1[1] + dw / 2, floor + dh),
            (d1[1] + dw / 2, floor), (xb, floor), (xb, zwK), (xa, zwK)]
    wall("HC-TG-K", f"Tường trước {hn} (hai cửa)", zr, hn, poly, (0, yK, 0), (1, 0, 0))
    wall("HC-TG-M", f"Tường hậu {hn}", zr, hn, [(xa, floor), (xb, floor), (xb, zwM), (xa, zwM)], (0, yM, 0), (1, 0, 0))
    rel("HC-TG-K", k_front, "Đỡ / chịu lực", "Gác lên đầu tường")
    rel("HC-TG-M", k_rear, "Đỡ / chịu lực", "Áp đầu tường")
    rel("HC-TB-T", "HC-TG-K", "Lắp ghép mộng", "Tường ống muống nối tường hậu cung")
    rel("HC-TB-P", "HC-TG-K", "Lắp ghép mộng", "Tường ống muống nối tường hậu cung")
