"""Tham số khung gỗ truyền thống và bộ dựng cấu kiện (hình học + quan hệ) từ tham số.

Hệ toạ độ mô hình (mm): X dọc nhà (theo gian), Y ngang nhà (theo hàng cột, 0 ở giữa), Z cao độ (±0 = sân).
Mỗi cấu kiện mang nguồn số liệu: "Bản vẽ" (đọc được từ bản vẽ) hoặc "Suy đoán theo kiểu thức" (dựng theo
quy tắc vì kèo truyền thống khi bản vẽ không thể hiện) để phân biệt rõ phần tin cậy và phần cần đối chiếu.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

import numpy as np

from .geom import board_vf, block_vf, frustum_vf, merge, lathe_vf, member_vf, prism_vf, section_ring, sweep_vf, to_solid

DRAWN = "Bản vẽ"
GUESS = "Suy đoán theo kiểu thức"
COL_TYPES = ("Cột cái", "Cột quân", "Cột hiên")
DEFAULT_SLOPE = 0.62                       # ~32°, độ dốc mái phổ biến của nhà gỗ Bắc Bộ


@dataclass
class FrameParams:
    site_name: str = "Di tích mới"
    heritage_type: str = "Đình"
    building_name: str = "Toà chính"
    bays: list = field(default_factory=lambda: [3000.0, 3600.0, 3000.0])     # khoảng cách trục dọc nhà (mm)
    rows: list = field(default_factory=lambda: [1500.0, 2400.0, 1500.0])     # khoảng cách hàng cột ngang nhà
    row_types: list = field(default_factory=lambda: ["Cột quân", "Cột cái", "Cột cái", "Cột quân"])
    row_diams: list = field(default_factory=lambda: [300.0, 360.0, 360.0, 300.0])
    n_chai: int = 0
    floor: float = 450.0                    # cao độ mặt nền
    heights: dict = field(default_factory=lambda: {"Cột cái": 4800.0, "Cột quân": 3500.0, "Cột hiên": 2800.0})
    ridge: float = 6600.0                   # cao độ nóc (đỉnh thượng lương)
    overhang: float = 900.0                 # độ đua mái tính từ hàng cột ngoài cùng
    roof_thk: float = 160.0                 # (cũ, không dùng)
    eave: float = 0.0                       # cao độ mép mái (diềm) giữa nhà; 0 = tự tính theo độ dốc
    dao_lift: float = -1.0                  # độ vểnh đầu đao; -1 = tự (theo loại hình, có chái hay không)
    dao_out: float = -1.0                   # độ đua thêm của góc đao trên mặt bằng; -1 = tự
    plinths: bool = True
    missing: list = field(default_factory=list)          # [(trục, hàng)] không có cột
    sources: dict = field(default_factory=dict)          # tham số → DRAWN / GUESS
    plinth_ratio: float = 1.7
    annex: dict = field(default_factory=dict)            # hậu cung nối sau (chữ Đinh) — xem annex.py; {} = không có
    parts: dict = field(default_factory=dict)            # kích thước / kiểu cấu kiện đọc từ bảng cấu kiện (xem PARTS_DOC)

    def to_dict(self):
        return asdict(self)

    # vị trí trục / hàng
    def xs(self):
        return [0.0] + list(np.cumsum(self.bays))

    def ys(self):
        y = [0.0] + list(np.cumsum(self.rows))
        c = (y[0] + y[-1]) / 2
        return [v - c for v in y]

    def col_height(self, t):
        return float(self.heights.get(t) or self.heights.get("Cột cái"))

    def validate(self) -> list[str]:
        e = []
        if not self.bays or any(b <= 300 for b in self.bays):
            e.append("Khoảng gian phải > 300 mm")
        if not self.rows or any(r <= 300 for r in self.rows):
            e.append("Khoảng hàng cột phải > 300 mm")
        if len(self.row_types) != len(self.rows) + 1 or len(self.row_diams) != len(self.rows) + 1:
            e.append("Số loại cột / đường kính phải bằng số hàng cột (= số khoảng hàng + 1)")
        if self.ridge <= self.floor + 1500:
            e.append("Cao độ nóc phải cao hơn mặt nền ít nhất 1,5 m")
        if self.eave and not (self.floor + 800 < self.eave < self.ridge - 500):
            e.append("Cao độ mép mái phải nằm giữa mặt nền và nóc")
        if 2 * self.n_chai >= len(self.bays):
            e.append("Số chái mỗi bên quá lớn so với số gian")
        return e


@dataclass
class Component:
    key: str
    ctype: str
    name: str
    zone: int
    system: str
    location: str
    material: str
    source: str
    solids: list
    dims: dict = field(default_factory=dict)
    relations: list = field(default_factory=list)         # (khoá đích, loại quan hệ, tên mộng)
    ifc: tuple = ("IfcBuildingElementProxy", None)


def zone_names(p: FrameParams) -> list[str]:
    n = len(p.bays)
    names = [""] * n
    inner = [i for i in range(n) if p.n_chai <= i < n - p.n_chai]
    for i in range(n):
        if i < p.n_chai:
            names[i] = "Chái trái" + (f" {i + 1}" if p.n_chai > 1 else "")
        elif i >= n - p.n_chai:
            names[i] = "Chái phải" + (f" {n - i}" if p.n_chai > 1 else "")
    m = len(inner)
    for k, i in enumerate(inner):
        if m % 2 == 1:
            c = m // 2
            if k == c:
                names[i] = "Gian giữa"
            else:
                side = "trái" if k < c else "phải"
                d = abs(k - c)
                names[i] = f"Gian {side}" + (f" {d}" if m > 3 else "")
        else:
            side = "trái" if k < m / 2 else "phải"
            d = int(m / 2 - k) if k < m / 2 else int(k - m / 2 + 1)
            names[i] = f"Gian {side}" + (f" {d}" if m > 2 else "")
    return names


def _cyl(p0, p1, r):
    return {"t": "cyl", "p0": [float(v) for v in p0], "p1": [float(v) for v in p1], "r": float(r)}


def _box(p0, p1, w, h, wdir):
    return {"t": "box", "p0": [float(v) for v in p0], "p1": [float(v) for v in p1], "w": float(w), "h": float(h),
            "wdir": [float(v) for v in wdir]}


PARTS_DOC = {                                # FrameParams.parts — mọi khoá đều tuỳ chọn; mm
    "hoanh": "cạnh / đường kính hoành", "hoanh_round": "hoành tròn", "hoanh_spc": "bước hoành",
    "hoanh_tm_gap": "hoành cuối → tim tàu mái (mm)", "cau_dau_top": "'hoanh': mặt trên câu đầu theo mặt dưới rui, khấc đầu dầm",
    "dau_cot_cai": "(cạnh, cao) đấu đầu cột cái dưới đuôi đầu dư", "dau_cot_quan": "(cạnh, cao) đấu đầu cột quân dưới đuôi kẻ truyền",
    "nach_tru": "vì nách: con chồng đuôi cắm trụ con chồng (VK3)", "dau_tru_con_chong": "(cạnh, cao)",
    "cot_tron_at_hoanh": "cột trốn dưới hoành thứ 2 từ nóc", "dep_thuong_luong": "(dài, rộng, cao)",
    "col_lean": "độ ngả đầu cột vào lòng nhà (tỉ lệ chiều cao)",
    "hoi_inset": "chái đồng tâm: đầu hồi + vì phụ lùi vào trong trục chái (mm, Xuân Dục 2030)",
    "qua_giang": "(rộng, cao, cao độ đáy so với nền) quá giang vì phụ", "cot_tron_2": "(đường kính, cạnh đấu, cao đấu)",
    "g_std": "khe lưng kẻ → đáy hoành", "van_dong": "dày ván dong (thay guốc trên lưng kẻ)",
    "vi_noc": "'chong_ruong' | 'gia_chieng' (cột trốn + xà lòng)",
    "vi_nach": "'ke_ngoi' | 'chong_ruong' (xà nách + con chồng, kẻ truyền liền bẩy)",
    "cau_dau": "(rộng, cao)", "dau_cot": "đấu đầu cột / bề ngang cấu kiện", "dau_du": "(rộng, cao)",
    "dau_du_len": "dài đầu dư", "ke": "(rộng, cao) tiết diện kẻ truyền", "ke_giua": "(rộng, cao) kẻ truyền vì gian giữa (VK1/2) — đầu bẩy chạm rồng", "xa_nach": "(rộng, cao)", "xa_doc": "(rộng, cao)",
    "con_chong_w": "rộng con chồng", "con_chong_h": "cao con chồng", "dau_con_chong": "(cạnh, cao)",
    "tru_con_chong": "đường kính trụ con chồng", "xa_long": "(rộng, cao, dài)", "cot_tron": "(đường kính, cao)",
    "dau_cot_tron": "(cạnh, cao)", "thuong_luong": "(rộng, cao) tiết diện ngũ giác", "coc_bang": "(dày, dài)",
    "dau_coc_bang": "(ngang, dọc, cao)", "tau_mai": "(dày, cao)", "la_mai": "(rộng, dày)", "rui_w": "bề rộng rui",
    "plinth_ratio": "cạnh chân tảng / D",
}
VO_MANG = 0.09                             # độ phồng má "vỏ măng" / bề ngang (bảng cấu kiện Xuân Dục: 30/330, 20/220)


def _beam(p0, p1, w, h, bulge=VO_MANG, ends=("vuong", "vuong"), round_r=None):
    """Xà / dầm gỗ thẳng p0→p1 (tâm tiết diện), tiết diện vỏ măng w×h; đầu "cuon" = lượn tròn góc dưới (mặt đứng)."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    ex = p1 - p0
    L = float(np.linalg.norm(ex))
    ex /= L
    ey = np.array([0, 0, 1.0]) - ex * ex[2]
    if np.linalg.norm(ey) < 1e-6:
        ey = np.array([1.0, 0, 0])
    ey /= np.linalg.norm(ey)
    ss = np.unique(np.r_[np.linspace(0, L, 8), np.linspace(0, min(0.7 * h, L / 2), 6), L - np.linspace(0, min(0.7 * h, L / 2), 6)])
    st = []
    for s_ in ss:
        zb = -h / 2
        for k, e in enumerate(ends):
            if e == "cuon":
                d = s_ if k == 0 else L - s_
                r = min(0.7 * h, L / 2)
                if d < r:
                    zb += r - math.sqrt(max(r * r - (r - d) ** 2, 0)) * 1.0
        st.append((s_, h / 2, min(zb, h / 2 - 0.25 * h)))
    V, F = member_vf(p0, ex, ey, st, w, bulge * w, 0.06 * h if round_r is None else round_r)
    return to_solid(V, F)


def _dau_solid(center, size, h, xdir=(1, 0, 0), depth=None, ratio=0.8, bands=(0.2, 0.3)):
    """Đấu vuông: đế (bands[0]·h) → cổ thắt cong lõm (bands[1]·h) → mặt trên phẳng; đáy rộng ratio·mặt trên.
    Theo bảng cấu kiện: đấu cột 600→500, 110/60/30; đấu con chồng 250→190, 25/15/10."""
    c = np.asarray(center, float)
    a, b = float(size), float(depth or size)
    hb, hn = bands[0] * h, bands[1] * h
    lv = [(0.0, ratio * a, ratio * b), (hb, ratio * a, ratio * b)]
    for f in np.linspace(0, 1, 5)[1:]:
        g = 1 - math.sqrt(max(1 - f * f, 0))                 # cong lõm: loe ra ở gần mặt trên
        lv.append((hb + hn * f, (ratio + (1 - ratio) * g) * a, (ratio + (1 - ratio) * g) * b))
    lv.append((h, a, b))
    V, F = block_vf(c, xdir, lv)
    return to_solid(V, F)


def _plinth(x, y, floor, z0, Dm, ratio=1.52):
    """Chân tảng: khối vuông (phần âm sàn) + gờ tròn nổi, lượn lên mặt kê bằng đường kính chân cột."""
    a = ratio * Dm
    V, F = block_vf((x, y, floor - 0.4 * Dm), (1, 0, 0), [(0, a, a), (0.4 * Dm, a, a)])
    sol = [to_solid(V, F)]
    hz = max(z0 - floor, 20.0)
    r0, r1 = 0.87 * a, 1.02 * Dm
    lv = [(0.0, r0, r0), (0.22 * hz, r0, r0)]
    for f in np.linspace(0, 1, 5)[1:]:
        g = math.sin(f * math.pi / 2)                           # lượn tròn (gờ lồi) lên mặt kê
        lv.append((0.22 * hz + 0.78 * hz * f, r0 + (r1 - r0) * g, r0 + (r1 - r0) * g))
    V, F = block_vf((x, y, floor), (1, 0, 0), lv, n_round=28)
    sol.append(to_solid(V, F))
    return sol


def roof_spec(p: FrameParams) -> dict:
    """Tính các tham số của hàm cao độ mái (xem roof.py) từ FrameParams."""
    xs, ys = p.xs(), p.ys()
    nb = len(p.bays)
    xm = (xs[0] + xs[-1]) / 2
    sides = _sides(p)
    y_c = float(np.mean([abs(ys[s["r0"]]) for s in sides.values()]))
    yk = float(np.mean([abs(ys[s["r1"]]) if s["r1"] is not None else abs(ys[s["r0"]]) for s in sides.values()]))
    wo = float(max(abs(y) for y in ys))
    kL, kR = p.n_chai, nb - p.n_chai
    ug = ((xm - xs[kL]) + (xs[kR] - xm)) / 2
    yq = yk                                              # hàng cột quân — chia hoành theo hàng cột
    ins = float((p.parts or {}).get("hoi_inset", 0.0) or 0.0)
    if ins and p.n_chai > 0:
        ug -= ins                                        # đầu hồi + vì phụ lùi vào trong trục chái (KT:24, VK7/8)
    uo = (xs[-1] - xs[0]) / 2
    X0, Y0 = uo + p.overhang, wo + p.overhang
    rui_h = 50.0
    S0 = p.ridge + rui_h * 1.18
    dc = max(p.row_diams[s["r0"]] for s in sides.values())
    if p.eave and p.eave > p.floor:
        eave = p.eave
    else:
        s0 = DEFAULT_SLOPE
        if p.sources.get("h:Cột cái") == DRAWN and y_c > 300:
            # giải ngược độ dốc để đầu cột cái (đáy câu đầu) đúng cao độ đọc từ bản vẽ
            hc, hoanh = max(350.0, 1.05 * dc), float(max(110, round(0.27 * dc, -1)))
            est = DEFAULT_SLOPE
            for _ in range(4):
                kf = math.sqrt(1 + est ** 2)
                est = (S0 - rui_h * kf - hoanh - 140 - hc - p.col_height("Cột cái")) / y_c
            if 0.35 <= est <= 1.0:
                s0 = est
        eave = S0 - s0 * Y0
    eave = min(max(eave, S0 - 1.1 * Y0, p.floor + 1200), S0 - 0.3 * Y0)
    s = (S0 - eave) / Y0
    hip = p.n_chai > 0 and ug + 300 < X0
    sc = s
    if hip:
        # mái chái và mái chính cùng xuống một cao độ diềm: sc/s = (Y0 − yk)/(X0 − ug).
        # Chái quá rộng / quá hẹp so với phần mái ngoài hàng cột quân → dời chân đầu hồi (yk) để dốc chái hợp lý;
        # nếu cần thì rút ngắn bờ nóc (mái bốn phía thuần, không đầu hồi).
        ratio = (Y0 - yk) / (X0 - ug)
        if ratio > 2.0:
            yk = Y0 - 2.0 * (X0 - ug)
        elif ratio < 0.6:
            yk = Y0 - (X0 - ug)
            if yk < 0:
                yk, ug = 0.0, X0 - Y0
        sc = s * (Y0 - yk) / (X0 - ug)
    big = p.heritage_type in ("Đình", "Chùa", "Đền", "Miếu", "Phủ", "Nghè")
    H = S0 - p.floor
    lift = p.dao_lift if p.dao_lift >= 0 else (min(1200.0, 0.12 * H) if hip and big else
                                                 0.05 * H if hip else 0.025 * H)
    out = p.dao_out if p.dao_out >= 0 else (0.8 * p.overhang if hip and big else 0.3 * p.overhang)
    return dict(xm=xm, ug=ug, yk=yk, S0=S0, s=s, sc=sc, X0=X0, Y0=Y0, uo=uo, wo=wo, lift=float(lift),
                out=float(out), p=4.0, hip=bool(hip), dg=350.0, rui_h=rui_h, lot_h=20.0, tile_h=18.0,
                course=160.0, tile_w=240.0, y_c=y_c, eave=eave, yq=yq, ins=ins)


def _sides(p: FrameParams) -> dict:
    ys = p.ys()
    out = {}
    for sg in (-1, 1):
        seq = sorted([j for j in range(len(ys)) if ys[j] * sg > 1], key=lambda j: abs(ys[j]))
        if not seq:
            seq = [int(np.argmin([abs(y) for y in ys]))]
        cai = [j for j in seq if p.row_types[j] == "Cột cái"]
        r0 = cai[0] if cai else seq[0]
        i0 = seq.index(r0)
        out[sg] = dict(seq=seq, r0=r0, r1=seq[i0 + 1] if i0 + 1 < len(seq) else None, outer=seq[i0 + 1:])
    return out


class _Mem:
    """Cấu kiện thẳng (kẻ, bẩy, câu đầu, con chồng…) trong mặt phẳng đứng qua A→B (mặt bằng).
    zA, zB: cao độ mặt trên tại A, B. h: chiều cao tiết diện (vuông góc trục), w: bề ngang."""

    def __init__(self, key, A, B, zA, zB, h, w, style, e0=0.0, e1=0.0, direct=False, bend=0.0, tb=1.0,
                 ends=("cuon", "cuon")):
        self.key, self.style, self.direct, self.ends = key, style, direct, ends
        self.bend, self.tb = float(bend), float(tb)    # đuôi cong vểnh: nâng thêm bend (mm) tại t=1, bắt đầu từ t=tb
        self.tail_seat = False                         # đuôi gác trên đấu đầu cột (kẻ chái đồng tâm)
        self.tmid = 0.8                                # kẻ truyền: bụng võng từ cột quân (t=0) tới cột hiên (t=tmid)
        self.Dq = 0.0                                  # kẻ truyền: đường kính cột quân (khấc đuôi gác đầu cột)
        self.taper = 0.38                              # bẩy / kẻ góc: thon dần ra đầu (0 = tiết diện đều, như kẻ góc XD)
        self.head = "bay"                              # "bay": mũi nhọn vểnh; "rong": đầu chạm (rồng) giữ khối, ngẩng nhẹ
        self.notch, self.notch_len = 0.0, 0.0          # câu đầu: khấc hạ mặt trên ở đầu dầm (hoành gác trên đầu cột cái)
        self.A, self.B = np.array(A, float), np.array(B, float)
        self.zA, self.zB, self.h, self.w, self.e0, self.e1 = zA, zB, h, w, e0, e1
        d = self.B - self.A
        self.L = float(np.hypot(*d))
        self.dir = d / self.L
        self.m = (zB - zA) / self.L
        self.kfm = math.sqrt(1 + self.m ** 2)

    def at(self, P):
        """(t, khoảng lệch ngang) của điểm mặt bằng P so với trục."""
        d = np.asarray(P, float) - self.A
        s = float(d @ self.dir)
        lat = abs(float(d[0] * self.dir[1] - d[1] * self.dir[0]))
        return s / self.L, lat

    def dzb(self, t):
        if self.bend <= 0 or self.tb >= 1:
            return 0.0
        return self.bend * float(np.clip((t - self.tb) / (1 - self.tb), 0, None)) ** 2

    def ztop(self, t):
        return self.zA + (self.zB - self.zA) * t + self.dzb(t)

    def depth(self, t):
        """Chiều cao tiết diện (vuông góc trục) tại t ∈ [0, 1] — dùng cả cho cao độ đầu cột đỡ bên dưới."""
        t = min(max(t, 0.0), 1.0)
        if self.style in ("bay", "kegoc"):
            return self.h * (1 - self.taper * t ** 1.6)
        if self.style == "ketruyen":                  # kẻ truyền liền bẩy: bụng võng chữ S (bao 470 / tiết diện 330)
            tm = self.tmid                            # giữa cột quân – cột hiên võng sâu; ngoài cột hiên thon dần
            if t < tm:
                return self.h * (1 - 0.2 * t / tm) * (1 + 0.45 * math.sin(math.pi * t / tm) ** 1.3)
            return self.h * (0.8 - 0.3 * ((t - tm) / max(1 - tm, 1e-6)) ** 1.4)
        if self.style == "caudau":                    # bụng giữa câu đầu hạ lên ~6% (bảng cấu kiện: 390 → 365)
            return self.h * (1 - 0.065 * math.sin(math.pi * t))
        return self.h

    def kt_prof(self, s_, L3=None):
        """Kẻ truyền liền bẩy: (mặt trên, chiều cao) vuông góc trục tại s (mm dọc trục, 0 = tim cột quân)."""
        L3 = L3 or self.L * self.kfm
        h, k = self.h, self.h / 330.0
        seat = 0.5 * self.Dq + 60 if self.Dq else 0.3 * self.e0
        flat = -max(-s_, 0.0) * abs(self.m) / self.kfm ** 2     # phía trong tim cột: lưng nằm ngang dưới xà nách
        if -seat <= s_ <= seat:
            return flat, 0.5 * h                       # khấc bậc: đuôi ngậm đầu cột quân, gác trên đấu
        if s_ < -seat:
            return flat, 0.9 * h                       # đầu trong ló vào gian nách dưới xà nách, mép đứng
        s_h, s_e = self.tmid * L3, L3 + self.e1
        u = 0.17 + 0.47 * s_ / s_h if s_ <= s_h else 0.64 + 0.36 * (s_ - s_h) / max(s_e - s_h, 1.0)
        tab = KE_TRUYEN_PROF if self.head != "rong" else [r for r in KE_TRUYEN_PROF if r[0] < 0.9] + KE_TRUYEN_RONG
        uu = [r[0] for r in tab]
        top = float(np.interp(u, uu, [r[1] for r in tab])) * k
        bot = float(np.interp(u, uu, [r[2] for r in tab])) * k
        return top, top - bot

    def ztop_surf(self, t):
        """Cao độ mặt lưng thật của cấu kiện (kẻ truyền võng chữ S nằm dưới đường lưng chuẩn)."""
        if self.style == "ketruyen":
            return self.ztop(t) + self.kt_prof(t * self.L * self.kfm)[0] * self.kfm
        return self.ztop(t)

    def zbot(self, t):
        if self.style == "ketruyen":
            tv, dep = self.kt_prof(t * self.L * self.kfm)
            return self.ztop(t) + (tv - dep) * self.kfm
        return self.ztop(t) - self.depth(t) * self.kfm

    def point(self, t, dz=0.0):
        P = self.A + self.dir * self.L * t
        return np.array([P[0], P[1], self.ztop(t) + dz])

    def stations(self, L3):
        """[(s, v_trên, v_dưới)] trong mặt phẳng cấu kiện (s dọc trục nghiêng, v vuông góc, mặt trên chuẩn = 0)."""
        h, e0, e1 = self.h, self.e0, self.e1
        a, b = -e0, L3 + e1
        ss = np.unique(np.r_[np.linspace(a, b, 26 if self.head != "rong" else 40), np.linspace(a, a + min(0.8 * h, (b - a) / 2), 6),
                             np.linspace(b - min(0.8 * h, (b - a) / 2), b, 6), [0.0, L3]])
        if self.style == "ketruyen":
            seat = 0.5 * self.Dq + 60 if self.Dq else 0.3 * e0
            s_h, s_e = self.tmid * L3, L3 + e1
            us = np.array([r[0] for r in KE_TRUYEN_PROF + KE_TRUYEN_RONG])
            sk = np.where(us <= 0.64, (us - 0.17) / 0.47 * s_h, s_h + (us - 0.64) / 0.36 * (s_e - s_h))
            ss = np.unique(np.r_[ss, [-seat - 1, -seat + 1, seat - 1, seat + 1], sk[(sk > a) & (sk < b)],
                                 np.linspace(0, b, 40)])
        nl = self.notch_len if self.style == "caudau" and self.notch > 0 else 0.0
        if nl:                                         # bậc khấc: hai trạm sát nhau cho mép đứng
            ss = np.unique(np.r_[ss, [nl - 25, nl + 25, L3 - nl - 25, L3 - nl + 25]])
        out = []
        for s_ in ss:
            t = s_ / L3
            top, dep = 0.0, self.depth(t)
            if self.style == "ketruyen":
                top, dep = self.kt_prof(s_, L3)
            elif self.head == "rong" and s_ > L3:
                hl = min(e1, 2.4 * h)                 # đầu chạm rồng: đủ khối tới ~2,4h cuối, ngẩng nhẹ, mõm thu
                f = float(np.clip((s_ - (b - hl)) / max(hl, 1), 0, 1))
                dep = self.depth(1) * (1 - 0.35 * f ** 1.5)
                top = 0.12 * h * f
            elif self.style in ("bay", "kegoc", "ketruyen") and s_ > L3:
                f = (s_ - L3) / max(e1, 1)            # mũi bẩy: thu nhọn, vểnh lên
                dep = self.depth(1) * (1 - 0.62 * f ** 0.8)
                top = 0.16 * h * f ** 2
            elif self.style == "ketruyen" and s_ < 0.5 * e0:
                dep = 0.5 * h                             # đuôi kẻ truyền khấc nửa, gác trên đấu đầu cột quân
            elif self.style in ("bay", "kegoc", "ketruyen") and s_ < 0:
                dep = self.depth(0) * (1 - 0.25 * min(-s_ / max(e0, 1), 1))     # đuôi: khấc bậc
            elif self.style == "caudau" and nl and (s_ <= nl or s_ >= L3 - nl):
                d = nl - s_ if s_ <= nl else s_ - (L3 - nl)
                f = float(np.clip((d + 25) / 50.0, 0, 1))          # khấc đầu câu đầu: hoành gác trên đầu cột cái
                top = -self.notch * f
                dep = h - self.notch * f
            elif self.style == "caudau" and not (0 <= s_ <= L3):
                d = -s_ if s_ < 0 else s_ - L3        # đầu dầm (ngoài tim cột) hạ bậc
                dep = h * (1 - 0.22 * min(d / 60.0, 1.0))
            elif self.style == "conchong":
                r = min(0.62 * h, (b - a) / 2)
                for k, e in enumerate(self.ends):
                    if e != "cuon":
                        continue
                    d = s_ - a if k == 0 else b - s_
                    if d < r:                          # đầu cuốn: lượn tròn góc dưới (mặt đứng)
                        dep -= r - math.sqrt(max(r * r - (r - d) ** 2, 0.0))
                dep = max(dep, 0.3 * h)
            elif self.style == "ke":                  # kẻ ngồi: vát đầu dưới
                d = b - s_
                if d < 0.4 * h:
                    dep -= 0.25 * h * (1 - d / (0.4 * h))
            if self.bend > 0:                          # đuôi cong vểnh (kẻ góc): nâng theo v
                top += self.dzb(max(s_, 0) / L3)
            out.append((s_, top, top - dep))
        return out

    def solid(self):
        A3 = np.array([self.A[0], self.A[1], self.zA])
        B3 = np.array([self.B[0], self.B[1], self.zB])
        ex = B3 - A3
        ex /= np.linalg.norm(ex)
        ey = np.array([0, 0, 1.0]) - ex * ex[2]
        ey /= np.linalg.norm(ey)
        L3 = float(np.linalg.norm(B3 - A3))
        st = self.stations(L3)
        V, F = member_vf(A3, ex, ey, st, self.w, VO_MANG * self.w, 0.06 * self.h)
        return to_solid(V, F)


# Kẻ truyền liền bẩy Xuân Dục (bảng cấu kiện VK3–VK6, KT:36/40, bao 3690 × 470, tiết diện 330; mặt cắt VK3 KT:33):
# (u, mặt trên, mặt dưới) theo mm ở tiết diện chuẩn 330, đo vuông góc trục từ đường lưng chuẩn (ván dong đặt trên).
# u = 0,17 tại tim cột quân, 0,64 tại cột hiên, 1 tại mũi. Bụng võng chữ S: hai mép cùng võng ở 1/3 trong, mỏng nhất
# chỗ gác cột hiên, phần bẩy ngoài lại dày, đáy lồi, mũi cắt vát chéo (VK3–6) — không vuốt mỏng vểnh lên.
KE_TRUYEN_PROF = [(0.17, 0, -360), (0.22, -30, -420), (0.30, -110, -465), (0.38, -125, -474), (0.44, -100, -445),
                  (0.50, -60, -410), (0.57, -30, -378), (0.64, -10, -350), (0.70, -5, -338), (0.78, -10, -345),
                  (0.84, -15, -385), (0.90, -20, -435), (0.95, -25, -465), (0.975, -25, -370), (1.0, -25, -90)]
# VK1/VK2 (gian giữa): đầu bẩy chạm ĐẦU RỒNG tròn khối (bảng VK1: 3630 × 540 × 350, thân 370) — mũi giữ khối, ngẩng nhẹ
KE_TRUYEN_RONG = [(0.90, -15, -440), (0.95, 10, -455), (0.985, 35, -400), (1.0, 35, -230)]


def _col_radii(D):
    """Cột "thượng thu hạ thách": to nhất ở 1/4 chiều cao, đầu ≈ 0,88 D, chân ≈ 0,86 D (thu nhẹ)."""
    f = [0.86, 0.93, 0.98, 1.0, 0.99, 0.97, 0.95, 0.93, 0.91, 0.89, 0.88]
    return [D / 2 * v for v in f]


def build(p: FrameParams) -> tuple[list[str], list[Component]]:
    from .roof import Roof
    xs, ys = p.xs(), p.ys()
    nb, nr = len(p.bays), len(ys)
    zn = zone_names(p)
    if p.annex:
        from .annex import annex_params
        _A = annex_params(p)
        zn = zn + [_A["conn_name"], _A["rear_name"]]
    miss = {tuple(m) for m in p.missing}
    rl = lambda j: chr(65 + j)
    comps: dict[str, Component] = {}
    sp = roof_spec(p)
    R = Roof(sp)
    xm, ug, yk, y_c = sp["xm"], sp["ug"], sp["yk"], sp["y_c"]
    yq = sp.get("yq", yk)
    X0, Y0, wo, uo, hip, s, sc, dg = sp["X0"], sp["Y0"], sp["wo"], sp["uo"], sp["hip"], sp["s"], sp["sc"], sp["dg"]
    kf = R.kf
    sides = _sides(p)
    kL, kR = p.n_chai, nb - p.n_chai
    concentric = bool(sp.get("ins")) and hip and p.n_chai > 0   # chái đồng tâm: vì đủ chỉ trên trục kL+1..kR-1
    vi_axes = list(range(kL + 1, kR)) if concentric else list(range(kL, kR + 1))
    # (k gốc, x, nhãn): vì chính trên trục + vì phụ (quá giang trên cột trốn 2) tại 3', 10'
    vi_iter = [(k, xs[k], str(k + 1)) for k in vi_axes]
    if concentric:
        vi_iter = [(kL, xm - ug, f"{kL + 1}P")] + vi_iter + [(kR, xm + ug, f"{kR + 1}P")]
    dc = max(p.row_diams[sd["r0"]] for sd in sides.values())
    PT = dict(p.parts or {})
    PR = lambda k, d=None: PT.get(k, d)
    rui_h, rui_w = sp["rui_h"], float(PR("rui_w", 90.0))
    hoanh = float(PR("hoanh", max(110, round(0.27 * dc, -1))))
    hoanh_round = bool(PR("hoanh_round", False))
    g_std = float(PR("g_std", 80.0))                  # khe lưng kẻ → đáy hoành (guốc / ván dong)
    van_dong = float(PR("van_dong", 0.0))             # >0: ván dong dày (mm) trên lưng kẻ thay cho guốc
    vi_noc = PR("vi_noc", "chong_ruong")              # "chong_ruong" | "gia_chieng" (trụ trốn + xà lòng)
    vi_nach = PR("vi_nach", "ke_ngoi")                # "ke_ngoi" | "chong_ruong" (xà nách + con chồng, kẻ truyền liền bẩy)
    off_p = rui_h * kf + hoanh                       # mặt chuẩn → đáy hoành
    off_k = off_p + g_std                            # mặt chuẩn → mặt trên kẻ / bẩy
    tl_w, tl_h = PR("thuong_luong", (max(180.0, 0.55 * dc), max(200.0, 0.6 * dc)))
    src_roof = GUESS + " (độ dốc mái" + (", cao độ nóc theo bản vẽ" if p.sources.get("ridge") == DRAWN else "") + ")"

    def add(key, ctype, name, zone, system, loc, mat, src, solids, dims=None, ifc=("IfcBuildingElementProxy", None)):
        c = Component(key, ctype, name, int(zone), system, loc, mat, src, solids, dict(dims or {}), [], ifc)
        comps[key] = c
        return c

    def rel(a, b, typ, joint=""):
        if a in comps and b in comps and a != b:
            comps[a].relations.append((b, typ, joint))

    def zone_x(x):
        for i in range(nb):
            if x <= xs[i + 1] + 1e-6:
                return i
        return nb - 1

    def base(x, y):
        return float(R.base(x, y))

    def pb(x, y, deformed=True, main=False):         # cao độ đáy hoành (main: theo mặt mái chính)
        z = float(R.main_z(y)) if main else base(x, y)
        return z - off_p + (float(R.lift_at(x, y)) if deformed else 0.0)

    has = lambda k, j: (k, j) not in miss
    cols = [(k, j) for k in range(nb + 1) for j in range(nr) if has(k, j)]
    ckey = lambda k, j: f"COT-{k + 1}-{rl(j)}"
    D = lambda j: p.row_diams[j]
    dau_n = [0]

    def dau(zone, at_xy, z_bot, h, size, xdir, below, above, name):
        if h < 15:
            if below and above:
                rel(below, above, "Đỡ / chịu lực", "Mộng ngõng")
            return None
        dau_n[0] += 1
        key = f"DAU-{dau_n[0]}"
        h = float(h)
        add(key, "Đấu", name, zone, "Khung gỗ", name.split(" ", 1)[-1], "Gỗ lim", GUESS,
            [_dau_solid((at_xy[0], at_xy[1], z_bot), size, h, xdir)],
            {"Width": round(size), "Height": round(h)}, ("IfcMember", "USERDEFINED"))
        if below:
            rel(below, key, "Đỡ / chịu lực", "Mộng ngõng")
        if above:
            rel(key, above, "Đỡ / chịu lực", "Mộng ngõng")
        return key

    # ── hoành: vị trí trên mặt bằng (chia đều theo từng đoạn: nóc→cột cái→cột quân→tàu mái) ─────
    spc = float(PR("hoanh_spc", 650.0))
    Ytm = Y0 - 150                                  # tim tàu mái
    n1 = max(1, int(round(y_c / spc)))
    n2 = max(1, int(round((yq - y_c) / spc))) if yq - y_c > 200 else 0
    g_tm = float(PR("hoanh_tm_gap", 230.0))         # hoành cuối → tim tàu mái (VK3: 560)
    n3 = max(1, int(round((Ytm - g_tm - yq) / spc)))
    # Sinh–Lão–Bệnh–Tử: đếm từ thượng lương (Sinh) tới tàu mái — tàu mái không rơi vào "Tử" (không là bội số của 4)
    if (n1 + n2 + n3 + 2) % 4 == 0:
        n3 = n3 + 1 if (Ytm - g_tm - yq) / (n3 + 1) >= 0.85 * spc else max(1, n3 - 1)
    W = list(np.linspace(0, y_c, n1 + 1)[1:])
    if n2:
        W += list(np.linspace(y_c, yq, n2 + 1)[1:])
    W += list(np.linspace(yq, Ytm - g_tm, n3 + 1)[1:])
    W = [float(w) for w in W]
    n_hoanh = len(W) + 2                            # kể cả thượng lương và tàu mái

    # ── cấu kiện chịu lực chính (kẻ, bẩy, câu đầu…) — trục thẳng, mặt trên song song mái ────────
    mems: list[_Mem] = []
    mem_meta = {}

    def kmem(key, ctype, name, zone, loc, A, B, h, w, style, e0=0.0, e1=0.0, direct=False, ifc=("IfcMember", "USERDEFINED"),
             zA=None, zB=None, mat="Gỗ lim", bend=0.0, tb=1.0, ends=("cuon", "cuon")):
        zA = base(*A) - off_k if zA is None else zA
        zB = base(*B) - off_k if zB is None else zB
        m = _Mem(key, A, B, zA, zB, h, w, style, e0, e1, direct, bend, tb, ends)
        mems.append(m)
        mem_meta[key] = (ctype, name, zone, loc, ifc, mat)
        return m

    hk = lambda Dm: max(220.0, 0.75 * Dm)            # chiều cao kẻ / bẩy
    wk = lambda Dm: max(140.0, 0.6 * Dm)             # bề ngang kẻ ≈ 0,6 D
    # vì kèo trên các trục vì (giữa hai vì hồi)
    cd_w, hc = PR("cau_dau", (0.65 * dc, max(350.0, 1.05 * dc)))
    ke_w, ke_h = PR("ke", (None, None))
    _dm = sorted(vi_axes, key=lambda k_: abs(xs[k_] - xm))
    mid_axes = set(_dm[:2]) if len(_dm) >= 2 and abs(abs(xs[_dm[0]] - xm) - abs(xs[_dm[1]] - xm)) < 1 else set(_dm[:1])
    for k in vi_axes:
        x = xs[k]
        zk = min(k, nb - 1)
        tag = f"V{k + 1}"
        jf, jb = sides[-1]["r0"], sides[1]["r0"]
        if PR("cau_dau_top") == "hoanh":
            # bản vẽ vì VK3: mặt trên câu đầu ≈ mặt dưới rui tại cột cái; đầu dầm khấc bậc, hoành gác trong khấc
            top_cd = pb(x, ys[jf], False) + hoanh - 20
        else:
            top_cd = pb(x, ys[jf], False) - 140
        mcd = kmem(f"CD-{k + 1}", "Câu đầu", f"Câu đầu vì {tag}", zk, f"Vì {tag}", (x, ys[jf]), (x, ys[jb]), hc, cd_w,
                   "caudau", e0=0.5 * dc + 160, e1=0.5 * dc + 160, direct=True, ifc=("IfcBeam", "BEAM"), zA=top_cd,
                   zB=top_cd)
        if PR("cau_dau_top") == "hoanh":
            mcd.notch, mcd.notch_len = hoanh - 10, 0.5 * hoanh + 30
        for sg, sn in ((-1, "trước"), (1, "sau")):
            sd = sides[sg]
            r0, r1 = sd["r0"], sd["r1"]
            y0 = ys[r0]
            if r1 is not None:
                y1 = ys[r1]
            if r1 is not None and vi_nach == "chong_ruong":          # xà nách + chồng rường (dựng sau), kẻ truyền liền bẩy
                giua = k in mid_axes and PR("ke_giua")       # VK1/VK2 gian giữa: kẻ to hơn, đầu bẩy chạm rồng
                kw_, kh_ = (PR("ke_giua") if giua else (ke_w or wk(D(r1)), ke_h or hk(D(r1))))
                mk = kmem(f"BAY-{k + 1}-{sn[0].upper()}", "Kẻ", f"Kẻ truyền liền bẩy {sn} vì {tag}", zk,
                          f"Vì {tag}, mái {sn}", (x, y1), (x, sg * Ytm), kh_, kw_, "ketruyen",
                          e0=(0.5 * D(r1) + 380) if ke_w else 0.6 * D(r1), e1=200 if ke_w else 300,
                          # đầu bẩy đỡ thẳng mặt dưới tàu mái (VK3: ván dong 2 vuốt hết ở tàu mái)
                          zB=base(x, sg * Ytm) - rui_h * kf - PR("tau_mai", (80.0, 230.0))[1] + 25 * kh_ / 330 * kf)
                mk.Dq = D(r1)
                if giua:
                    mk.head = "rong"
                oh = [j for j in sd["outer"][1:] if abs(ys[j]) < Ytm - 200]
                if oh:                                                # cột hiên: chỗ kẻ hết võng, bắt đầu thon thành bẩy
                    mk.tmid = float(np.clip((abs(ys[oh[0]]) - abs(y1)) / (Ytm - abs(y1)), 0.3, 0.9))
                continue
            if r1 is not None:
                kmem(f"KN-{k + 1}-{sn[0].upper()}", "Kẻ", f"Kẻ ngồi {sn} vì {tag}", zk, f"Vì {tag}, mái {sn}",
                     (x, y0 + sg * 0.5 * D(r0)), (x, y1), hk(D(r1)), wk(D(r1)), "ke", e1=0.45 * D(r1), direct=True)
                start = (x, y1)
                tailD = D(r1)
            else:
                start, tailD = (x, y0), D(r0)
            kmem(f"BAY-{k + 1}-{sn[0].upper()}", "Bẩy", f"Bẩy {sn} vì {tag}", zk, f"Vì {tag}, mái {sn}",
                 start, (x, sg * Ytm), hk(tailD), wk(tailD), "bay", e0=0.3 * tailD, e1=260)
    chai_tail = {}                                     # (k, j) → kẻ / bẩy chái có đuôi gác trên đầu cột (k, j)
    if hip:
        for sgx, sx in ((-1, "trái"), (1, "phải")):
            ke = kL if sgx < 0 else kR
            xe = xs[ke]
            ax_out = [k for k in (range(0, kL + int(concentric)) if sgx < 0 else range(kR + 1 - int(concentric), nb + 1))]
            zc = 0 if sgx < 0 else nb - 1
            # kẻ chái theo từng hàng: hàng trong (|y| ≤ yk) từ vì hồi; hàng ngoài từ cột nằm trên đường góc
            for j in range(nr):
                w = abs(ys[j])
                if w <= yk + 1:
                    A, Dm = (xe, ys[j]), D(j)
                    if concentric:
                        rq_ = sides[-1 if ys[j] < 0 else 1]["r1"]
                        Dm = D(rq_ if rq_ is not None else j)
                else:
                    uh = float(R.hip_u(w))
                    if concentric:
                        cand = [k for k in ax_out if has(k, j) and abs(xs[k] - xm) > uh + 300]
                        key_ = lambda k: abs(xs[k] - xm)
                    else:
                        cand = [k for k in ax_out if has(k, j) and abs(abs(xs[k] - xm) - uh) < 0.35 * max(p.bays)]
                        key_ = lambda k: abs(abs(xs[k] - xm) - uh)
                    if not cand:
                        continue
                    kk = min(cand, key=key_)
                    A, Dm = (xs[kk], ys[j]), D(j)
                    if abs(xs[kk] - xm) >= X0 - 400:
                        continue
                Bx = xm + sgx * (X0 - 150)
                if abs(Bx - A[0]) < 300:
                    continue
                zA = float(R.chai_z(max(abs(A[0] - xm), ug))) - off_k
                if concentric:
                    inner_row = w <= yk + 1
                    mkc = kmem(f"KC-{sx[0].upper()}-{rl(j)}", "Kẻ",
                               f"{'Kẻ truyền' if inner_row else 'Bẩy'} chái {sx} hàng {rl(j)}", zc,
                               f"Chái {sx}, hàng {rl(j)}", A, (Bx, ys[j]), ke_h or hk(Dm), ke_w or wk(Dm),
                               "ketruyen" if inner_row else "bay", e0=0.6 * Dm, e1=300 if inner_row else 260, zA=zA)
                    mkc.tail_seat = True
                    ua = abs(A[0] - xm)
                    outs = [abs(xs[k] - xm) for k in ax_out if has(k, j) and ua + 200 < abs(xs[k] - xm) < X0 - 400]
                    if inner_row and outs:                      # cột hiên trục 2: chỗ kẻ hết võng
                        mkc.tmid = float(np.clip((min(outs) - ua) / (X0 - 150 - ua), 0.3, 0.9))
                    chai_tail[(kk if w > yk + 1 else (kL if sgx < 0 else kR), j)] = mkc
                    continue
                kmem(f"KC-{sx[0].upper()}-{rl(j)}", "Kẻ", f"Kẻ chái {sx} hàng {rl(j)}", zc, f"Chái {sx}, hàng {rl(j)}",
                     A, (Bx, ys[j]), hk(Dm), wk(Dm), "bay", e0=0.3 * Dm, e1=260, zA=zA)
            # bẩy ở trục chái (mái chính, ngoài đường góc)
            for k in ax_out:
                u = abs(xs[k] - xm)
                if u >= X0 - 300:
                    continue
                wh = float(R.hip_w(u))
                for sg, sn in ((-1, "trước"), (1, "sau")):
                    if concentric:
                        cand = [j for j in sides[sg]["seq"] if has(k, j) and abs(ys[j]) > wh + 300]
                        jkey = lambda j: abs(ys[j])
                    else:
                        cand = [j for j in sides[sg]["seq"] if has(k, j) and abs(abs(ys[j]) - wh) < 0.35 * max(p.rows)]
                        jkey = lambda j: abs(abs(ys[j]) - wh)
                    if not cand:
                        continue
                    j0 = min(cand, key=jkey)
                    if abs(ys[j0]) >= Ytm - 300:
                        continue
                    if concentric:
                        mb = kmem(f"BAY-{k + 1}-{sn[0].upper()}", "Bẩy", f"Bẩy {sn} trục {k + 1} ({'chái ' + sx})", zc,
                                  f"Chái {sx}, mái {sn}", (xs[k], ys[j0]), (xs[k], sg * Ytm), ke_h or hk(D(j0)),
                                  ke_w or wk(D(j0)), "bay", e0=0.6 * D(j0), e1=260)
                        mb.tail_seat = True
                        chai_tail[(k, j0)] = mb
                        continue
                    kmem(f"BAY-{k + 1}-{sn[0].upper()}", "Bẩy", f"Bẩy {sn} trục {k + 1} ({'chái ' + sx})", zc,
                         f"Chái {sx}, mái {sn}", (xs[k], ys[j0]), (xs[k], sg * Ytm), hk(D(j0)), wk(D(j0)), "bay",
                         e0=0.3 * D(j0), e1=260)
            # kẻ góc: từ cột quân góc của vì hồi, chéo theo đường góc tới đầu đao
            for sg, sn in ((-1, "trước"), (1, "sau")):
                r1 = sides[sg]["r1"] if sides[sg]["r1"] is not None else sides[sg]["r0"]
                A = (xm + sgx * ug, sg * yk)              # chân đường góc (trùng cột quân góc khi chái chuẩn)
                # đầu kẻ góc dừng dưới chỗ nối tàu mái – tàu đao (như đầu bẩy); phần đua ra mũi đao do tàu đao gánh
                wB = Ytm if Ytm > yk + 300 else Y0 - 60
                B = (xm + sgx * float(R.hip_u(wB)), sg * wB)
                # đuôi kẻ góc cong vểnh theo đầu đao (thẳng tới hàng cột ngoài cùng — điểm tựa cuối — rồi mới cong),
                # để lưng kẻ luôn cách mặt mái như các bẩy; tàu đao chỉ còn là thanh mỏng gác trên lưng kẻ
                w_last = max(abs(y_) for y_ in ys)
                tb = float(np.clip((w_last - yk) / max(wB - yk, 1), 0.0, 0.9))
                kg_w, kg_h = PR("ke_goc", (1.1 * wk(D(r1)), 1.2 * hk(D(r1))))
                kg_len = PR("ke_goc_len")
                if kg_len:
                    # số đo (XD KT:23A): kẻ góc là dầm THẲNG tiết diện đều, dài kg_len; đuôi xuyên mộng qua cột trốn,
                    # đầu chạm rồng vươn quá cột đỡ góc đao — độ vồng đầu đao do tàu đao gánh, không uốn kẻ
                    e0 = 0.5 * float(PR("cot_tron_2", (360,))[0]) + 60
                    zB_ = None
                    vd_lo = PR("ke_goc_vd_lo")
                    if vd_lo:
                        # ván dong đầu kẻ thấp hơn ván dong đuôi (XD: 200 → 450): kẻ góc THOẢI hơn đường góc mái,
                        # lưng kẻ gần mặt mái ở cột góc, xa dần lên đuôi. Lấy cao độ lưng kẻ dưới hoành ngoài cùng
                        wH = max(w_ for w_ in W if w_ < wB)
                        H_ = (xm + sgx * float(R.hip_u(wH)), sg * wH)
                        zA_ = base(*A) - off_k
                        zH_ = pb(*H_) - (float(vd_lo) - 0.5 * hoanh)
                        tH = (wH - yk) / max(wB - yk, 1.0)
                        zB_ = zA_ + (zH_ - zA_) / tH
                    mg = kmem(f"KG-{sx[0].upper()}{sn[0].upper()}", "Kẻ", f"Kẻ góc {sn} {sx}", zc, f"Góc mái {sn} {sx}",
                              A, B, kg_h, kg_w, "kegoc", e0=e0, e1=200, zB=zB_)
                    mg.taper, mg.head = 0.0, "rong"
                    mg.e1 = max(200.0, float(kg_len) / mg.kfm - mg.L - e0)
                else:
                    kmem(f"KG-{sx[0].upper()}{sn[0].upper()}", "Kẻ", f"Kẻ góc {sn} {sx}", zc, f"Góc mái {sn} {sx}",
                         A, B, kg_h, kg_w, "kegoc", e0=0.3 * D(r1), e1=200,
                         bend=0.92 * float(R.lift_at(*B)), tb=tb)

    # ── cột (cao độ đầu cột suy từ cấu kiện nó đỡ — không cấu kiện nào lơ lửng), đá tảng ─────────
    col_top, col_load = {}, {}
    dcc = PR("dau_cot_cai")                            # (cạnh, cao) đấu đầu cột cái — dưới đuôi đầu dư (VK3: 600 × 200)
    dcq = PR("dau_cot_quan")                           # (cạnh, cao) đấu đầu cột quân — dưới đuôi kẻ truyền (VK3: 570 × 150)
    dd_h0 = float(PR("dau_du", (0.5 * dc, 0.62 * hc))[1])
    under = lambda m: (0.8 * dd_h0 + float(dcc[1])) if (m.style == "caudau" and dcc) else 0.0
    for (k, j) in cols:
        P = (xs[k], ys[j])
        best, loads = None, []
        for m in mems:
            t, lat = m.at(P)
            if lat > 0.35 * D(j) + 0.5 * m.w or t * m.L < -m.e0 - 1 or t * m.L > m.L + m.e1 + 1:
                continue
            tail = not m.direct and t * m.L < 0.6 * D(j)
            if tail and not ((m.style == "ketruyen" or m.tail_seat) and dcq):
                continue                                  # đuôi kẻ cắm vào thân cột (mộng), không đè đầu cột
            zb = m.zbot(min(max(t, 0.0), 1.0))
            if tail:
                zb = m.ztop(0.0) - 0.5 * m.h * m.kfm             # đuôi kẻ khấc nửa
            loads.append((m, t, zb))
            if tail:                                      # kẻ truyền: đuôi gác trên đấu đầu cột quân, xà nách đè lên
                v = zb - float(dcq[1])
            else:
                v = zb - (under(m) if m.direct else max(90.0, 0.3 * D(j)))
            best = v if best is None else min(best, v)
        if best is None:
            best = base(*P) - off_k - 300
        col_top[(k, j)] = best
        col_load[(k, j)] = loads
    z_seat = lambda Dm: p.floor + (0.12 * Dm if p.plinths else 0)
    for (k, j) in cols:
        t = p.row_types[j]
        x, y = xs[k], ys[j]
        Dm = D(j)
        if concentric and k in (kL, kR) and j in (sides[-1]["r0"], sides[1]["r0"]):
            rq_ = sides[-1 if y < 0 else 1]["r1"]           # KT:24: trục chái, hàng cột cái → vòng cột quân
            if rq_ is not None:
                t, Dm = p.row_types[rq_], D(rq_)
        z0, top = z_seat(Dm), col_top[(k, j)]
        lean = float(PR("col_lean", 0.0)) * (top - z0)  # đầu cột ngả vào lòng nhà (VK3: ≈1,6 % chiều cao)
        yt = y - math.copysign(min(lean, abs(y)), y) if abs(y) > 1 else y
        V, F = lathe_vf((x, y, z0), (x, yt, top), _col_radii(Dm), 20)
        zone = min(k, nb - 1)
        corner = p.missing and k in (0, nb) and j in (0, nr - 1) and not has(k, 1 if j == 0 else nr - 2)
        nm = f"Cột đỡ góc đao {rl(j)}{k + 1}" if corner else f"{t} {rl(j)}{k + 1}"
        add(ckey(k, j), t, nm, zone, "Khung gỗ", f"Trục {k + 1}-{rl(j)}", "Gỗ lim",
            DRAWN + " (vị trí, đường kính); chiều cao suy theo mái", [to_solid(V, F)],
            {"Diameter": Dm, "Height": round(top - z0)}, ("IfcColumn", "COLUMN"))
        if p.plinths:
            a = PR("plinth_ratio", 1.52) * Dm
            sol = _plinth(x, y, p.floor, z0, Dm, a / Dm)
            add(f"DT-{k + 1}-{rl(j)}", "Đá tảng", f"Chân tảng {rl(j)}{k + 1}", zone, "Nền móng", f"Trục {k + 1}-{rl(j)}",
                "Đá xanh", GUESS, sol, {"Width": round(a), "Height": round(0.4 * Dm + z0 - p.floor)},
                ("IfcFooting", "PAD_FOOTING"))
            rel(f"DT-{k + 1}-{rl(j)}", ckey(k, j), "Đỡ / chịu lực", "Kê tự do (chân cột đặt trên mặt tảng)")

    # ── ghi các cấu kiện thẳng + đấu giữa đầu cột và cấu kiện ──────────────────────────────────
    for m in mems:
        ctype, name, zone, loc, ifc, mat = mem_meta[m.key]
        dims = {"Length": round((m.L + m.e0 + m.e1) * (m.kfm if m.style == "kegoc" else 1.0)), "Width": round(m.w),
                "Height": round(m.h)}
        add(m.key, ctype, name, zone, "Khung gỗ", loc, mat, GUESS, [m.solid()], dims, ifc)
    for (k, j), loads in col_load.items():
        top = col_top[(k, j)]
        for m, t, zb in loads:
            P = (xs[k], ys[j])
            if m.style == "caudau" and dcc:
                dau(min(k, nb - 1), P, top, float(dcc[1]), float(dcc[0]), m.dir.tolist(), ckey(k, j), None,
                    f"Đấu đầu cột {rl(j)}{k + 1}")
                rel(ckey(k, j), m.key, "Đỡ / chịu lực", "Qua đấu cột và đuôi đầu dư")
            elif (m.style == "ketruyen" or m.tail_seat) and dcq and t * m.L < 0.6 * D(j):
                dau(min(k, nb - 1), P, top, zb - top, float(dcq[0]), m.dir.tolist(), ckey(k, j), m.key,
                    f"Đấu đầu cột {rl(j)}{k + 1}")
            elif m.direct and zb - top < 15:
                rel(ckey(k, j), m.key, "Đỡ / chịu lực", "Mộng ngõng đầu cột" if m.style == "caudau" else "Mộng sập đầu cột")
            else:
                dau(min(k, nb - 1), P, top, zb - top, PR("dau_cot", 1.3) * m.w, m.dir.tolist(), ckey(k, j), m.key,
                    f"Đấu đầu cột {rl(j)}{k + 1}")
    for m in mems:                                     # đuôi kẻ / bẩy cắm vào thân cột
        for (k, j) in cols:
            t, lat = m.at((xs[k], ys[j]))
            if lat < 0.5 * D(j) and abs(t * m.L) < 0.6 * D(j) and not m.direct:
                rel(m.key, ckey(k, j), "Lắp ghép mộng", "Mộng xuyên đuôi kẻ vào thân cột")

    # ── đầu dư, chồng rường, thượng lương trên câu đầu ───────────────────────────────────────────
    W_in = sorted([w for w in W if w < y_c - 1], reverse=True)
    tl_top = {}
    cc_w = float(PR("con_chong_w", 0.5 * dc))                 # bề ngang con chồng (bảng: 220)
    cc_fix = PR("con_chong_h", None)                          # chiều cao con chồng (bảng: 220); None = theo khe
    dau_cc = PR("dau_con_chong", (max(1.3 * cc_w, 1.3 * hoanh), None))
    dd_w, dd_h = PR("dau_du", (0.5 * dc, 0.62 * hc))
    dd_len = PR("dau_du_len", None)
    tru_d = float(PR("tru_con_chong", 0.55 * dc))
    n_tru = [0]

    def seat(zk, xy, z_below, z_need, below_key, above_key, label, size):
        """Kê cấu kiện trên lên cấu kiện dưới: khe nhỏ → một đấu; khe lớn → trụ (con chồng) + đấu."""
        gap = z_need - z_below
        hd = float(dau_cc[1] or np.clip(0.3 * gap, 40, 0.28 * size))
        if gap - hd > 150:
            n_tru[0] += 1
            tk = f"TCC-{n_tru[0]}"
            add(tk, "Trụ trốn", f"Trụ {label}", zk, "Khung gỗ", label.split(" vì ")[-1], "Gỗ lim", GUESS,
                [_cyl((xy[0], xy[1], z_below), (xy[0], xy[1], z_need - hd), tru_d / 2)],
                {"Diameter": round(tru_d), "Height": round(gap - hd)}, ("IfcMember", "STRUT"))
            if below_key:
                rel(below_key, tk, "Đỡ / chịu lực", "Mộng ngõng chân trụ")
            dau(zk, xy, z_need - hd, hd, size, (0, 1, 0), tk, above_key, f"Đấu {label}")
        else:
            dau(zk, xy, z_below, gap, size, (0, 1, 0), below_key, above_key, f"Đấu {label}")

    def con_chong(key, name, zk, tag, A, B, ztop, below_z, ends):
        gap = ztop - below_z
        hcc = float(cc_fix) if cc_fix else float(np.clip(gap - 120, 0.45 * dc, 0.95 * dc))
        lift = float(np.clip(hcc - (gap - 20), 0.0, 0.55 * hoanh)) if cc_fix else 0.0
        hcc = min(hcc, max(gap + lift - 20, 0.3 * hcc))
        ztop = ztop + lift
        m = _Mem(key, A, B, ztop, ztop, hcc, cc_w, "conchong",
                 e0=(0.4 * hoanh + 70) if ends[0] == "cuon" else 0.0, e1=0.4 * hoanh + 70, ends=ends)
        add(key, "Con chồng", name, zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS, [m.solid()],
            {"Length": round(m.L + m.e0 + m.e1), "Width": round(cc_w), "Height": round(hcc)}, ("IfcMember", "USERDEFINED"))
        return hcc - lift                                  # ztop (gốc) − giá trị trả về = đáy con chồng

    late = []                                          # quan hệ tới cấu kiện dựng sau (xà nách)
    ct2 = {}                                           # (sgx, sg) → cột trốn 2 của vì phụ
    for k, x, lb in vi_iter:
        phu = lb.endswith("P")
        zk = zone_x(x) if phu else min(k, nb - 1)
        tag = f"V{lb}"
        span = abs(ys[sides[1]["r0"]] - ys[sides[-1]["r0"]])
        if phu:
            # VK7/8: quá giang trên hai cột trốn 2; cột trốn 2 đứng trên xà nách dọc hàng D/E (VK9–12)
            sgx = -1 if x < xm else 1
            sx = "trái" if sgx < 0 else "phải"
            jf_, jb_ = sides[-1]["r0"], sides[1]["r0"]
            qg_w, qg_h, qg_z = PR("qua_giang", (0.75 * cd_w, 0.8 * hc, None))
            c2d, c2a, c2h = PR("cot_tron_2", (0.9 * dc, 1.2 * dc, 100.0))
            yD = 0.5 * (abs(ys[jf_]) + abs(ys[jb_]))
            top = (p.floor + float(qg_z) + qg_h) if qg_z else pb(x, yD, False) - float(dau_cc[1] or 60.0)
            cd_key = f"CD-{lb}"
            add(cd_key, "Quá giang", f"Quá giang vì phụ {tag} (chái {sx})", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS,
                [_beam((x, -yD - 0.5 * c2d, top - qg_h / 2), (x, yD + 0.5 * c2d, top - qg_h / 2), qg_w, qg_h,
                       ends=("cuon", "cuon"))],
                {"Length": round(2 * yD + c2d), "Width": round(qg_w), "Height": round(qg_h)}, ("IfcBeam", "BEAM"))
            hxn = float(PR("xa_nach", (0, max(160.0, 0.62 * dc)))[1])
            for sg, sn in ((-1, "trước"), (1, "sau")):
                r0 = sides[sg]["r0"]
                kc = next((m for m in mems if m.key == f"KC-{sx[0].upper()}-{rl(r0)}"), None)
                zxn = (kc.ztop(0.0) + hxn) if kc is not None else top - qg_h - 1200
                xn_key = f"XD-{(kL + 1) if sgx < 0 else kR}-{rl(r0)}"
                ck2 = f"CTR2-{lb}-{sn[0].upper()}"
                add(ck2, "Cột trốn", f"Cột trốn 2 {sn} vì phụ {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS,
                    [_cyl((x, sg * yD, zxn + c2h), (x, sg * yD, top - qg_h), c2d / 2)],
                    {"Diameter": round(c2d), "Height": round(top - qg_h - zxn - c2h)}, ("IfcColumn", "COLUMN"))
                rel(ck2, cd_key, "Đỡ / chịu lực", "Mộng ngõng đầu cột trốn ngậm quá giang")
                dk2 = dau(zk, (x, sg * yD), zxn, float(c2h), float(c2a), (1, 0, 0), None, ck2,
                          f"Đấu cột trốn 2 {sn} vì {tag}")
                late.append((xn_key, dk2 or ck2, "Đỡ / chịu lực", "Mộng ngõng"))
                ct2[(sgx, sg)] = (ck2, x, sg * yD, zxn, xn_key)
                kg = f"KG-{sx[0].upper()}{sn[0].upper()}"
                rel(kg, ck2, "Lắp ghép mộng", "Mộng xuyên đuôi kẻ góc vào cột trốn 2")
                dau(zk, (x, sg * yD), top, pb(x, sg * yD, False) - top, max(dau_cc[0], 1.4 * hoanh), (0, 1, 0), cd_key,
                    None, f"Đấu đầu quá giang {sn} vì {tag}")
        else:
            cd = next(m for m in mems if m.key == f"CD-{lb}")
            top, cd_key = cd.zA, cd.key
        for sg, sn in ((-1, "trước"), (1, "sau")) if not phu else ():
            r0 = sides[sg]["r0"]
            y0 = ys[r0]
            # đầu dư: con nêm dưới câu đầu, đuôi (thấp, có bậc) xuyên qua cột cái, đầu chạm (rồng) ló vào lòng nhà
            L = (dd_len - 0.35 * D(r0)) if dd_len else 0.22 * span + 0.5 * D(r0)
            zt = top - hc
            ex = np.array([0, -sg, 0.0])
            st = []
            for s_ in np.unique(np.r_[np.linspace(-0.35 * D(r0), L, 22), L - np.linspace(0, 0.6 * dd_h, 6)]):
                f_ = float(np.clip((s_ - 0.5 * D(r0)) / max(0.45 * L - 0.5 * D(r0), 1), 0, 1))
                dep = dd_h * (0.8 + 0.2 * (3 * f_ ** 2 - 2 * f_ ** 3))
                d = L - s_
                r = 0.55 * dd_h
                if d < r:                                       # đầu cuốn tròn phía dưới
                    dep -= r - math.sqrt(max(r * r - (r - d) ** 2, 0))
                st.append((s_, 0.0, -max(dep, 0.35 * dd_h)))
            V, F = member_vf((x, y0, zt), ex, (0, 0, 1), st, dd_w, VO_MANG * dd_w, 0.06 * dd_h)
            add(f"DD-{k + 1}-{sn[0].upper()}", "Đầu dư", f"Đầu dư {sn} vì {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim",
                GUESS, [to_solid(V, F)], {"Length": round(L + 0.35 * D(r0)), "Width": round(dd_w), "Height": round(dd_h)},
                ("IfcMember", "USERDEFINED"))
            rel(f"DD-{k + 1}-{sn[0].upper()}", cd_key, "Đỡ / chịu lực", "Đỡ dưới câu đầu")
            if has(k, r0):
                rel(f"DD-{k + 1}-{sn[0].upper()}", ckey(k, r0), "Lắp ghép mộng", "Mộng xuyên qua cột cái")
            # hoành trên đầu cột cái: đấu trên đầu câu đầu
            dau(zk, (x, y0), top, pb(x, y0, False) - top, max(dau_cc[0], 1.4 * hoanh), (0, 1, 0), cd_key, None,
                f"Đấu đầu câu đầu {sn} vì {tag}")
        below, below_key = top, cd_key
        inner = list(W_in)
        tlb = base(x, 0) - rui_h * kf - tl_h
        if vi_noc == "gia_chieng" and W_in:
            # giá chiêng: hai cột trốn trên câu đầu, đầu cột ngậm xà lòng; con chồng từ cột trốn vươn ra đỡ hoành
            xl_w, xl_h, xl_len = PR("xa_long", (0.65 * dc, 0.65 * dc, 0.48 * span))
            a = xl_len / 2
            ct_d, _ = PR("cot_tron", (0.6 * dc, None))
            dct = PR("dau_cot_tron", (1.3 * ct_d, 70.0))
            hd0 = float(dau_cc[1] or 60.0)
            h_in = float(cc_fix or 0.55 * dc)
            Wi = sorted(W_in)
            on_xl = []                                         # hoành gác thẳng trên xà lòng (trên đầu cột trốn)
            if PR("cot_tron_at_hoanh") and len(Wi) >= 2 and Wi[1] < a:
                a = Wi[1]                                      # VK3: cột trốn ±870 ≈ hoành 2; xà lòng 2060 vươn đầu cuốn
                inner, outer, on_xl = Wi[:1], Wi[2:], [Wi[1]]
                zx = pb(x, a, False) - hd0
            else:
                inner = [w for w in W_in if w <= a + 0.5 * ct_d]
                outer = [w for w in W_in if w > a + 0.5 * ct_d]
                zx = (pb(x, inner[0], False) - h_in - hd0) if inner else tlb - 0.6 * tl_h - 300
            if zx - xl_h - (top + dct[1]) < 250:
                inner = list(W_in)                             # mái quá thấp: về chồng rường
            else:
                xl = f"XL-{lb}"
                hx_ = max(xl_len / 2, a + 0.5 * ct_d) if on_xl else a + 0.5 * ct_d
                add(xl, "Xà lòng", f"Xà lòng vì {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS,
                    [_beam((x, -hx_, zx - xl_h / 2), (x, hx_, zx - xl_h / 2), xl_w, xl_h,
                           ends=("cuon", "cuon") if on_xl else ("vuong", "vuong"))],
                    {"Length": round(2 * hx_), "Width": round(xl_w), "Height": round(xl_h)}, ("IfcBeam", "BEAM"))
                for w in on_xl:
                    for sg in (-1, 1):
                        dau(zk, (x, sg * w), zx, pb(x, w, False) - zx, dau_cc[0], (0, 1, 0), xl, None,
                            f"Đấu đỡ hoành trên xà lòng vì {tag}")
                for sg, sn in ((-1, "trước"), (1, "sau")):
                    ck = f"CTR-{lb}-{sn[0].upper()}"
                    z_ct0 = top + float(dct[1])
                    add(ck, "Cột trốn", f"Cột trốn {sn} vì {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS,
                        [_cyl((x, sg * a, z_ct0), (x, sg * a, zx - xl_h), ct_d / 2)],
                        {"Diameter": round(ct_d), "Height": round(zx - xl_h - z_ct0)}, ("IfcMember", "STRUT"))
                    dau(zk, (x, sg * a), top, float(dct[1]), float(dct[0]), (0, 1, 0), cd_key, ck,
                        f"Đấu cột trốn {sn} vì {tag}")
                    rel(ck, xl, "Đỡ / chịu lực", "Mộng ngõng đầu cột trốn ngậm xà lòng")
                    bz, bk = top, cd_key
                    for lv, w in enumerate(sorted(outer, reverse=True), 1):
                        ztop = pb(x, sg * w, False)
                        key = f"CC-{lb}-{sn[0].upper()}{lv}"
                        hcc = con_chong(key, f"Con chồng {sn} tầng {lv} vì {tag}", zk, tag, (x, sg * a), (x, sg * w),
                                        ztop, bz, ("vuong", "cuon"))
                        seat(zk, (x, sg * w), bz, ztop - hcc, bk, key, f"dưới con chồng {sn} tầng {lv} vì {tag}", dau_cc[0])
                        rel(key, ck, "Lắp ghép mộng", "Mộng xuyên đuôi con chồng vào cột trốn")
                        bz, bk = ztop, key
                below, below_key = zx, xl
        for lv, w in enumerate(inner, 1):
            ztop = pb(x, w, False)
            key = f"CC-{lb}-{lv}"
            hcc = con_chong(key, f"Con chồng (rường) tầng {lv} vì {tag}", zk, tag, (x, -w), (x, w), ztop, below,
                            ("cuon", "cuon"))
            for sg in (-1, 1):
                seat(zk, (x, sg * w), below, ztop - hcc, below_key, key, f"dưới con chồng tầng {lv} vì {tag}", dau_cc[0])
            below, below_key = ztop, key
        gap = tlb - below
        tl_top[lb] = (below_key, below, gap)
        if gap > 260 and not PR("coc_bang"):
            hp = gap - 160
            add(f"TT-{lb}", "Trụ trốn", f"Trụ trốn vì {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim", GUESS,
                [_cyl((x, 0, below), (x, 0, below + hp), 0.3 * dc)], {"Height": round(hp)},
                ("IfcMember", "STRUT"))
            rel(below_key, f"TT-{lb}", "Đỡ / chịu lực", "Mộng ngõng")
            tl_top[lb] = (f"TT-{lb}", below + hp, 160.0)

    # ── xà: nối đầu các cột kề nhau (dọc nhà và ngang nhà), trừ nhịp câu đầu ─────────────────────
    jf, jb = sides[-1]["r0"], sides[1]["r0"]
    in_core = lambda j: min(jf, jb) <= j <= max(jf, jb)
    r0s = {sides[-1]["r0"], sides[1]["r0"]}
    r1s = {sd["r1"] for sd in sides.values() if sd["r1"] is not None}
    xa_top = {}
    on_ke = vi_nach == "chong_ruong" and bool(PR("dau_cot_quan"))
    ke_of = lambda k, sg_: next((m for m in mems if m.key == f"BAY-{k + 1}-{'T' if sg_ < 0 else 'S'}"), None)
    for (k, j) in cols:
        for (k2, j2) in ((k + 1, j), (k, j + 1)):
            if (k2, j2) not in col_top:
                continue
            along = k2 != k
            if not along and k in vi_axes and in_core(j) and in_core(j2):
                continue
            Dm = min(D(j), D(j2))
            top = min(col_top[(k, j)], col_top[(k2, j2)]) - 20
            hx, wx = max(160.0, 0.62 * Dm), max(110.0, 0.45 * Dm)
            wx, hx = PR("xa_doc" if along else "xa_nach", (wx, hx))
            mk = None
            if on_ke and not along and k in vi_axes:
                if not (in_core(j) or in_core(j2)):
                    continue                                   # VK3: giữa cột quân – cột hiên chỉ có kẻ truyền
                mk = ke_of(k, -1 if ys[j] + ys[j2] < 0 else 1)
                if mk is not None:
                    top = mk.ztop(0.0) + hx                    # xà nách đè lên lưng đuôi kẻ ở đầu cột quân
            mch = None
            if concentric:
                for kk_, jj_ in ((k, j), (k2, j2)):
                    m_ = chai_tail.get((kk_, jj_))
                    if m_ is not None and abs(m_.dir[0 if along else 1]) > 0.9:
                        ok_, oj_ = (k2, j2) if (kk_, jj_) == (k, j) else (k, j)
                        if (xs[ok_] - xs[kk_]) * m_.dir[0] + (ys[oj_] - ys[jj_]) * m_.dir[1] < 0:
                            mch = m_                           # xà nằm phía đuôi kẻ (vào trong nhà)
                if mch is not None:
                    top = mch.ztop(0.0) + hx                   # VK9/VK13: xà nách đè lưng đuôi kẻ chái ở đầu cột
            if mch is not None:
                nm = "Xà nách"
                name = f"Xà nách chái hàng {rl(j)} trục {k + 1}–{k2 + 1}" if along else f"Xà nách chái trục {k + 1} {rl(j)}–{rl(j2)}"
                zone, loc = min(k, nb - 1), f"Chái, {'hàng ' + rl(j) if along else 'trục ' + str(k + 1)}"
                key = f"XD-{k + 1}-{rl(j)}" if along else f"XN-{k + 1}-{rl(j)}{rl(j2)}"
                wd = (0, 1, 0) if along else (1, 0, 0)
            elif along:
                nm = "Xà thượng" if j in r0s else "Xà dọc"
                name = f"{nm} hàng {rl(j)} {zn[k].lower()}"
                zone, loc = k, f"{zn[k]}, hàng {rl(j)}"
                key = f"XD-{k + 1}-{rl(j)}"
                wd = (0, 1, 0)
            else:
                nm = "Xà nách"
                name = (f"Xà nách {rl(j)}–{rl(j2)} vì V{k + 1}" if k in vi_axes else f"Xà ngang chái {rl(j)}–{rl(j2)} trục {k + 1}")
                zone, loc = min(k, nb - 1), f"Trục {k + 1}"
                key = f"XN-{k + 1}-{rl(j)}{rl(j2)}"
                wd = (1, 0, 0)
            p0 = (xs[k], ys[j], top - hx / 2)
            p1 = (xs[k2], ys[j2], top - hx / 2)
            xa_top[key] = top
            add(key, nm, name, zone, "Liên kết dọc" if along else "Khung gỗ", loc, "Gỗ lim", GUESS,
                [_beam(p0, p1, wx, hx)], {"Length": round(math.dist(p0, p1)), "Width": round(wx), "Height": round(hx)},
                ("IfcBeam", "BEAM"))
            for kk, jj in ((k, j), (k2, j2)):
                rel(ckey(kk, jj), key, "Lắp ghép mộng", "Mộng xuyên")
            if mk is not None:
                rel(mk.key, key, "Đỡ / chịu lực", "Xà nách đè lưng đuôi kẻ")
            if mch is not None:
                rel(mch.key, key, "Đỡ / chịu lực", "Xà nách đè lưng đuôi kẻ chái")
    for a_, b_, t_, j_ in late:
        rel(a_, b_, t_, j_)

    # ── vì nách kiểu chồng rường: xà nách (đầu cột quân → thân cột cái), trụ + con chồng xếp bậc đỡ hoành ──
    if vi_nach == "chong_ruong":
        for k in vi_axes:
            x, zk, tag = xs[k], min(k, nb - 1), f"V{k + 1}"
            for sg, sn in ((-1, "trước"), (1, "sau")):
                r0, r1 = sides[sg]["r0"], sides[sg]["r1"]
                if r1 is None or not (has(k, r0) and has(k, r1)):
                    continue
                y0, y1 = ys[r0], ys[r1]
                xn = f"XN-{k + 1}-{rl(min(r0, r1))}{rl(max(r0, r1))}"
                bz = xa_top.get(xn, min(col_top[(k, r0)], col_top[(k, r1)]) - 20)   # mặt trên xà nách
                bk = xn
                cdm = next(m for m in mems if m.key == f"CD-{k + 1}")
                cd_bot = cdm.zA - hc - 10                      # con chồng nách ăn vào thân cột cái dưới đáy câu đầu
                ws = sorted([w for w in W if abs(y0) + 0.6 * D(r0) < w < abs(y1) - 0.5 * D(r1)], reverse=True)
                hcn = float(cc_fix or 0.55 * dc)
                lv = 0
                if on_ke:                                      # hoành trên đầu cột quân gác trên xà nách
                    dau(zk, (x, y1), bz, pb(x, y1, False) - bz, dau_cc[0], (0, 1, 0), xn, None,
                        f"Đấu đỡ hoành trên xà nách {sn} vì {tag}")
                if PR("nach_tru") and len(ws) >= 3:
                    hd = float(dau_cc[1] or 50.0)
                    w0, w1, w2 = ws[0], ws[1], ws[2]
                    td_w, td_h = PR("dau_tru_con_chong", (1.2 * tru_d, 50.0))
                    # con chồng trên đầu trụ (VK3 "con chồng 4"): đuôi vào thân cột cái, đầu cuốn đỡ hoành w2
                    k4, z4 = f"CCN-{k + 1}-{sn[0].upper()}1", min(pb(x, sg * w2, False) - hd, cd_bot)
                    h4 = con_chong(k4, f"Con chồng vì nách {sn} tầng 1 vì {tag}", zk, tag,
                                   (x, y0 + sg * 0.5 * D(r0)), (x, sg * w2), z4, bz, ("vuong", "cuon"))
                    rel(k4, ckey(k, r0), "Lắp ghép mộng", "Mộng xuyên đuôi con chồng vào thân cột cái")
                    dau(zk, (x, sg * w2), z4, pb(x, sg * w2, False) - z4, dau_cc[0], (0, 1, 0), k4, None,
                        f"Đấu đỡ hoành trên con chồng vì nách {sn} tầng 1 vì {tag}")
                    n_tru[0] += 1
                    tk = f"TCC-{n_tru[0]}"
                    dk_ = dau(zk, (x, sg * w2), bz, float(td_h), float(td_w), (0, 1, 0), bk, None,
                              f"Đấu trụ con chồng vì nách {sn} vì {tag}")
                    add(tk, "Trụ trốn", f"Trụ con chồng vì nách {sn} vì {tag}", zk, "Khung gỗ", f"Vì {tag}", "Gỗ lim",
                        GUESS, [_cyl((x, sg * w2, bz + td_h), (x, sg * w2, z4 - h4), tru_d / 2)],
                        {"Diameter": round(tru_d), "Height": round(z4 - h4 - bz - td_h)}, ("IfcMember", "STRUT"))
                    rel(dk_ or bk, tk, "Đỡ / chịu lực", "Mộng ngõng chân trụ")
                    rel(tk, k4, "Đỡ / chịu lực", "Mộng ngõng đầu trụ")
                    # con chồng dưới cùng (VK3 "con chồng 6"): nằm trên xà nách, đỡ hoành w0
                    k6, z6 = f"CCN-{k + 1}-{sn[0].upper()}3", pb(x, sg * w0, False) - hd
                    h6 = con_chong(k6, f"Con chồng vì nách {sn} tầng 3 vì {tag}", zk, tag,
                                   (x, sg * 0.5 * (w1 + w2)), (x, sg * w0), z6, bz, ("cuon", "cuon"))
                    seat(zk, (x, sg * 0.5 * (w0 + w1)), bz, z6 - h6, bk, k6, f"dưới con chồng vì nách {sn} tầng 3 vì {tag}",
                         dau_cc[0])
                    dau(zk, (x, sg * w0), z6, pb(x, sg * w0, False) - z6, dau_cc[0], (0, 1, 0), k6, None,
                        f"Đấu đỡ hoành trên con chồng vì nách {sn} tầng 3 vì {tag}")
                    # con chồng giữa (VK3 "con chồng 5"): đuôi cắm vào trụ, đầu cuốn đỡ hoành w1, kê đấu trên con chồng 6
                    k5, z5 = f"CCN-{k + 1}-{sn[0].upper()}2", pb(x, sg * w1, False) - hd
                    h5 = con_chong(k5, f"Con chồng vì nách {sn} tầng 2 vì {tag}", zk, tag, (x, sg * w2), (x, sg * w1),
                                   z5, z6, ("vuong", "cuon"))
                    seat(zk, (x, sg * w1), z6, z5 - h5, k6, k5, f"dưới con chồng vì nách {sn} tầng 2 vì {tag}", dau_cc[0])
                    rel(k5, tk, "Lắp ghép mộng", "Mộng xuyên đuôi con chồng vào trụ")
                    dau(zk, (x, sg * w1), z5, pb(x, sg * w1, False) - z5, dau_cc[0], (0, 1, 0), k5, None,
                        f"Đấu đỡ hoành trên con chồng vì nách {sn} tầng 2 vì {tag}")
                    for w in ws[3:]:                            # hoành sát cột cái: kê trên con chồng đầu trụ
                        seat(zk, (x, sg * w), z4, pb(x, sg * w, False), k4, None, f"đỡ hoành vì nách {sn} vì {tag}",
                             dau_cc[0])
                    ws = []
                for w in ws:
                    zh = pb(x, sg * w, False)                  # đáy hoành
                    zc = min(zh, cd_bot)
                    if zc - hcn - bz < 40:                     # hết chỗ xếp thêm tầng: hoành kê trụ / đấu trên con chồng dưới
                        seat(zk, (x, sg * w), bz, zh, bk, None, f"đỡ hoành vì nách {sn} vì {tag}", dau_cc[0])
                        continue
                    lv += 1
                    key = f"CCN-{k + 1}-{sn[0].upper()}{lv}"
                    hcc = con_chong(key, f"Con chồng vì nách {sn} tầng {lv} vì {tag}", zk, tag,
                                    (x, y0 + sg * 0.5 * D(r0)), (x, sg * w), zc, bz, ("vuong", "cuon"))
                    seat(zk, (x, sg * w), bz, zc - hcc, bk, key, f"dưới con chồng vì nách {sn} tầng {lv} vì {tag}",
                         dau_cc[0])
                    if zh - zc > 15:
                        dau(zk, (x, sg * w), zc, zh - zc, dau_cc[0], (0, 1, 0), key, None,
                            f"Đấu đỡ hoành trên con chồng vì nách {sn} tầng {lv} vì {tag}")
                    rel(key, ckey(k, r0), "Lắp ghép mộng", "Mộng xuyên đuôi con chồng vào thân cột cái")
                    bz, bk = zc, key

    # ── hoành, thượng lương ──────────────────────────────────────────────────────────────────
    purl = []                                          # (key, kiểu 'x'|'y', toạ độ cố định, a, b)

    def beam_along(key, ctype, name, zone, loc, pts_xy, zfun, hgt, wid, mat="Gỗ lim", shape="rect"):
        P = np.array([[x_, y_, zfun(x_, y_)] for x_, y_ in pts_xy])
        lifted = max(float(R.lift_at(x_, y_)) for x_, y_ in pts_xy) > 3
        if lifted:
            n = max(3, int(math.dist(P[0][:2], P[-1][:2]) / 400) + 1)
            Q = np.array([P[0] + (P[-1] - P[0]) * t for t in np.linspace(0, 1, n)])
            X, Y, _ = R.deform(Q[:, 0], Q[:, 1], np.zeros(n))
            Zs = np.array([zfun(a, b) for a, b in zip(Q[:, 0], Q[:, 1])])
            path = np.stack([X, Y, Zs], -1)
        else:
            path = np.array([P[0], P[-1]])
        if shape == "round":
            ang = np.linspace(0, 2 * math.pi, 16, endpoint=False)
            prof = [(hgt / 2 * math.cos(a_), hgt / 2 * math.sin(a_)) for a_ in ang]
        else:
            ring = section_ring(wid, hgt, 0.0, 0.12 * hgt, pitch=0.38 * hgt if shape == "pent" else 0.0)
            prof = [(float(a_), float(b_ + hgt / 2)) for a_, b_ in ring]
        V, F = sweep_vf(path, prof)
        sol = [to_solid(V, F)]
        add(key, ctype, name, zone, "Hệ mái", loc, mat, src_roof, sol,
            {"Length": round(math.dist(P[0][:2], P[-1][:2])), "Width": round(wid), "Height": round(hgt)},
            ("IfcBeam", "BEAM") if ctype != "Hoành" else ("IfcMember", "PURLIN"))

    def segments(umax):
        cuts = sorted({xm - umax, xm + umax} | {x_ for _, x_, _ in vi_iter if abs(x_ - xm) < umax - 50})
        return list(zip(cuts, cuts[1:]))
    u_gab = (ug + 0.6 * dg + 80) if hip else X0 - 60
    for i, (xa, xb) in enumerate(segments(u_gab)):
        zone = zone_x((xa + xb) / 2)
        key = f"TL-{i + 1}"
        beam_along(key, "Thượng lương", f"Thượng lương {zn[zone].lower()}", zone, zn[zone], [(xa, 0), (xb, 0)],
                   lambda x_, y_: float(R.main_z(0)) - rui_h * kf - tl_h / 2, tl_h, tl_w, "Gỗ mít", shape="pent")
        purl.append((key, "x", 0.0, xa, xb))
    for k, xv, lb in vi_iter:
        seg = next(kk for kk, kind, c0, a_, b_ in purl if kk.startswith("TL") and a_ - 1 <= xv <= b_ + 1)
        bk, btop, gap = tl_top[lb]
        cb = PR("coc_bang")                              # (dày, dài) — bảng cấu kiện: 80 × 420
        if cb and gap > 120:
            zk = zone_x(xv)
            dcb = PR("dau_coc_bang", (1.2 * tl_w, 2.0 * tl_w, 70.0))      # (ngang thượng lương, dọc vì, cao)
            hd = min(float(dcb[2]), 0.4 * gap)
            dk = f"DCB-{lb}"
            V, F = block_vf((xv, 0, btop), (1, 0, 0), [(0, 0.85 * dcb[0], 0.85 * dcb[1]), (0.4 * hd, dcb[0], dcb[1]),
                                                          (hd, dcb[0], dcb[1])])
            add(dk, "Đấu", f"Đấu cọc báng vì V{lb}", zk, "Khung gỗ", f"Vì V{lb}", "Gỗ lim", GUESS, [to_solid(V, F)],
                {"Width": round(dcb[1]), "Height": round(hd)}, ("IfcMember", "USERDEFINED"))
            rel(bk, dk, "Đỡ / chịu lực", "Mộng chốt")
            z0, zt = btop + hd, btop + gap + 0.5 * tl_h            # đỉnh cọc báng ngậm nửa thượng lương
            lc, nw, nd = float(cb[1]), tl_w + 10, 0.5 * tl_h
            dep = PR("dep_thuong_luong")                     # (dài dọc nóc, rộng, cao) — VK3: 450 × 250 × 150
            if dep and gap - hd > float(dep[2]) + 20:
                zd = btop + gap                                # đáy thượng lương
                V, F = block_vf((xv, 0, zd - dep[2]), (1, 0, 0), [(0, dep[0], dep[1]), (dep[2], dep[0], dep[1])])
                dpk = f"DEP-{lb}"
                add(dpk, "Đấu", f"Dép thượng lương vì V{lb}", zk, "Khung gỗ", f"Vì V{lb}", "Gỗ lim", GUESS,
                    [to_solid(V, F)], {"Length": round(dep[0]), "Width": round(dep[1]), "Height": round(dep[2])},
                    ("IfcMember", "USERDEFINED"))
                rel(dpk, seg, "Đỡ / chịu lực", "Dép kê thượng lương")
                nw, nd = float(dep[1]) + 10, float(dep[2]) + 0.5 * tl_h
            poly = [(-lc / 2, 0), (lc / 2, 0), (lc / 2, zt - z0), (nw / 2 + 0.12 * lc, zt - z0), (nw / 2, zt - z0 - nd),
                    (-nw / 2, zt - z0 - nd), (-nw / 2 - 0.12 * lc, zt - z0), (-lc / 2, zt - z0)]
            V, F = prism_vf(poly, (xv, 0, z0), (0, 1, 0), (0, 0, 1), float(cb[0]))
            ck = f"CB-{lb}"
            add(ck, "Cọc báng", f"Cọc báng vì V{lb}", zk, "Khung gỗ", f"Vì V{lb}", "Gỗ lim", GUESS, [to_solid(V, F)],
                {"Length": round(lc), "Width": round(cb[0]), "Height": round(zt - z0)}, ("IfcMember", "USERDEFINED"))
            rel(dk, ck, "Đỡ / chịu lực", "Mộng chốt")
            rel(ck, seg, "Đỡ / chịu lực", "Khấc chữ U ngậm thượng lương")
            if f"DEP-{lb}" in comps:
                rel(ck, f"DEP-{lb}", "Đỡ / chịu lực", "Khấc chữ U ngậm dép")
        else:
            dau(zone_x(xv), (xv, 0), btop, gap, max(1.3 * 0.55 * dc, 1.2 * tl_w), (0, 1, 0), bk, seg,
                f"Đấu đỡ thượng lương vì V{lb}")
    for sg, sn, sc_ in ((-1, "trước", "T"), (1, "sau", "S")):
        for q, w in enumerate(W, 1):
            umax = (ug + 0.6 * dg + 80 if w <= yk + 1 else float(R.hip_u(w))) if hip else X0 - 60
            for i, (xa, xb) in enumerate(segments(umax)):
                zone = zone_x((xa + xb) / 2)
                key = f"HO-{sc_}{q}-{i + 1}"
                beam_along(key, "Hoành", f"Hoành {q + 1} mái {sn} {zn[zone].lower()}", zone, f"{zn[zone]}, mái {sn}",
                           [(xa, sg * w), (xb, sg * w)], lambda x_, y_: pb(x_, y_, main=True) + hoanh / 2, hoanh, hoanh,
                           shape="round" if hoanh_round else "rect")
                purl.append((key, "x", sg * w, xa, xb))
    ring_u = {}
    if hip:
        for sgx, sx in ((-1, "trái"), (1, "phải")):
            zc = 0 if sgx < 0 else nb - 1
            rings = [(ug + 0.6 * dg + 40, float(R.hip_w(ug + 0.6 * dg + 40)))] + \
                    [(float(R.hip_u(w)), w) for w in W if w > yk + 1]
            if len(rings) > 1 and rings[1][0] - rings[0][0] < 0.6 * spc:
                rings = rings[1:]
            ring_u[sgx] = rings
            for q, (u, wmax) in enumerate(rings, 1):
                x = xm + sgx * u
                key = f"HO-{'L' if sgx < 0 else 'R'}{q}"
                beam_along(key, "Hoành", f"Hoành chái {sx} {q}", zc, f"Chái {sx}", [(x, -wmax), (x, wmax)],
                           lambda x_, y_: pb(x_, y_) + hoanh / 2, hoanh, hoanh, shape="round" if hoanh_round else "rect")
                purl.append((key, "y", x, -wmax, wmax))

    # ── vì chái đồng tâm: con chồng xếp bậc trên xà nách chái đỡ hoành (VK9–12, VK13–20) ────────
    def chai_stack(zk, tag, keyp, tail_xy, tail_key, base_z, base_key, targets):
        bz, bk, lv = base_z, base_key, 0
        hcn = float(cc_fix or 0.55 * dc)
        for xy, zh in sorted(targets, key=lambda t_: t_[1]):
            if zh - hcn - bz < 40:
                seat(zk, xy, bz, zh, bk, None, f"đỡ hoành vì {tag}", dau_cc[0])
                continue
            lv += 1
            key = f"{keyp}{lv}"
            hcc = con_chong(key, f"Con chồng tầng {lv} vì {tag}", zk, tag, tail_xy, xy, zh, bz, ("vuong", "cuon"))
            seat(zk, xy, bz, zh - hcc, bk, key, f"dưới con chồng tầng {lv} vì {tag}", dau_cc[0])
            if tail_key:
                rel(key, tail_key, "Lắp ghép mộng", "Mộng xuyên đuôi con chồng")
            bz, bk = zh, key

    if concentric and vi_nach == "chong_ruong":
        for sgx, sx in ((-1, "trái"), (1, "phải")):
            k3 = kL if sgx < 0 else kR
            u3 = abs(xs[k3] - xm)
            for sg, sn in ((-1, "trước"), (1, "sau")):
                L_, S_ = sx[0].upper(), sn[0].upper()
                kg = f"KG-{L_}{S_}"
                # VK9–12: xà nách hàng cột cái (trục 3 → 4), con chồng đuôi cắm cột trốn 2, đỡ hoành chái giữa 3' và trục 3
                if (sgx, sg) in ct2:
                    ck2, xc, yc_, zxn, xn_key = ct2[(sgx, sg)]
                    zk = zone_x(xc)
                    r0 = sides[sg]["r0"]
                    tg = [((xm + sgx * u, ys[r0]), pb(xm + sgx * u, ys[r0]))
                          for u, wmax in ring_u.get(sgx, []) if ug + 0.5 * D(r0) < u < u3 + 0.6 * D(r0) and wmax > abs(ys[r0])]
                    chai_stack(zk, f"chái {sx} hàng {rl(r0)}", f"CCH-{L_}{S_}-{rl(r0)}", (xc, yc_), ck2,
                               xa_top.get(xn_key, zxn), xn_key if xn_key in comps else None, tg)
                # VK13–20: vì cụt góc — xà nách cột quân góc → cột hiên (dọc hàng C và dọc trục 3), con chồng đỡ hoành
                r1 = sides[sg]["r1"]
                if r1 is None or not has(k3, r1):
                    continue
                for (kk, jj), m_ in chai_tail.items():
                    if m_.key.startswith("KC-") and jj == r1 and (xs[kk] - xm) * sgx > 0:          # hàng C, trục 2
                        k2_ = kk
                        a_, b_ = sorted((k2_, k3))
                        xn_key = f"XD-{a_ + 1}-{rl(r1)}"
                        if xn_key not in xa_top:
                            continue
                        u2 = abs(xs[k2_] - xm)
                        tg = [((xm + sgx * u, ys[r1]), pb(xm + sgx * u, ys[r1]))
                              for u, wmax in ring_u.get(sgx, []) if u3 + 0.5 * D(r1) < u < u2 + 0.6 * D(jj)
                              and wmax > abs(ys[r1])]
                        chai_stack(min(a_, nb - 1), f"cụt góc {sn} {sx} hàng {rl(r1)}", f"CCG-{L_}{S_}-{rl(r1)}",
                                   (xm + sgx * u3, ys[r1]), kg, xa_top[xn_key], xn_key, tg)
                    if m_.key.startswith("BAY-") and kk == k3 and ys[jj] * sg > 0:              # trục 3, hàng B
                        a_, b_ = sorted((jj, r1))
                        xn_key = f"XN-{k3 + 1}-{rl(a_)}{rl(b_)}"
                        if xn_key not in xa_top:
                            continue
                        tg = [((xs[k3], sg * w), pb(xs[k3], sg * w, main=True)) for w in W
                              if abs(ys[r1]) + 0.5 * D(r1) < w < abs(ys[jj]) + 0.6 * D(jj)]
                        chai_stack(min(k3, nb - 1), f"cụt góc {sn} {sx} trục {k3 + 1}", f"CCG-{L_}{S_}-{k3 + 1}",
                                   (xs[k3], ys[r1]), kg, xa_top[xn_key], xn_key, tg)

    # ── guốc: kê giữa lưng kẻ / bẩy và hoành ─────────────────────────────────────────────────
    for m in mems:
        if m.style not in ("ke", "bay", "kegoc", "ketruyen"):
            continue
        sol, tops, hits = [], [], []
        for key, kind, c0, a, b in purl:
            if kind == "x":
                if abs(m.dir[1]) < 1e-6:
                    continue
                t = (c0 - m.A[1]) / (m.dir[1] * m.L)
                Pp = m.A + m.dir * m.L * t
                if not (a - 1 <= Pp[0] <= b + 1):
                    continue
            else:
                if abs(m.dir[0]) < 1e-6:
                    continue
                t = (c0 - m.A[0]) / (m.dir[0] * m.L)
                Pp = m.A + m.dir * m.L * t
                if not (a - 1 <= Pp[1] <= b + 1):
                    continue
            if not ((-0.8 * m.e0 / m.L if m.style == "ketruyen" else 0.02) < t < 1.0 + m.e1 / m.L):
                continue
            if m.style == "ketruyen" and on_ke and t * m.L < (0.3 * m.Dq if m.Dq else 0.5 * m.e0) + 0.5 * hoanh:
                continue
            zt = m.ztop_surf(min(t, 1.0))
            gh = pb(*Pp, main=(kind == "x")) - zt
            if van_dong > 0:
                hits.append(t)
                rel(m.key, key, "Đỡ / chịu lực", "Hoành gác khấc ván dong")
                continue
            if gh > 12:
                V, F = frustum_vf((Pp[0], Pp[1], zt), 0.85 * m.w, 0.9 * m.w, 1.25 * hoanh + 60, 1.05 * m.w, gh, m.dir.tolist())
                sol.append(to_solid(V, F))
                tops.append(key)
            rel(m.key, key, "Đỡ / chịu lực", "Qua guốc" if gh > 12 else "Hoành gác lưng kẻ")
        if hits:                                       # ván dong: tấm dọc lưng kẻ, khấc chữ U ngậm hoành
            ctype, name, zone, loc, _, _ = mem_meta[m.key]
            hits.sort()
            t0, t1 = hits[0] - 140 / m.L, hits[-1] + 140 / m.L
            t0, t1 = max(t0, -m.e0 / m.L), min(t1, 1.0 + 0.5 * m.e1 / m.L)
            parts_t = [(t0, t1)] if (t1 - t0) * m.L < 1900 else [(t0, (t0 + t1) / 2), ((t0 + t1) / 2, t1)]
            vd_split = PR("ke_goc_vd") if m.style == "kegoc" else None
            if vd_split:                               # chia theo bảng cấu kiện, tấm 1 (ngắn nhất) ở phía đầu kẻ
                fr_ = np.cumsum([0.0] + [float(v) for v in vd_split][::-1]) / float(sum(vd_split))
                tt_ = t0 + (t1 - t0) * fr_
                parts_t = [(float(tt_[i]), float(tt_[i + 1])) for i in range(len(vd_split))][::-1]
            thk = van_dong * (2 if m.style == "kegoc" else 1)
            for pi_, (ta, tb_) in enumerate(parts_t, 1):
                tt = np.linspace(ta, tb_, 18)
                bot = [(t_ * m.L, m.ztop_surf(min(max(t_, 0.0), 1.0)) - 10) for t_ in tt]
                top_ = [(t_ * m.L, pb(*(m.A + m.dir * m.L * t_)) + 0.5 * hoanh) for t_ in tt[::-1]]
                poly = bot + top_
                V, F = prism_vf(poly, (m.A[0], m.A[1], 0.0), (m.dir[0], m.dir[1], 0.0), (0, 0, 1), thk)
                vk = f"VD-{m.key}-{pi_}"
                add(vk, "Ván dong", f"Ván dong {pi_} trên {name[0].lower() + name[1:]}", zone, "Khung gỗ", loc, "Gỗ lim",
                    GUESS, [to_solid(V, F)], {"Length": round((tb_ - ta) * m.L), "Width": round(thk),
                                              "Height": round(max(b_ for _, b_ in top_) - min(b_ for _, b_ in bot))},
                    ("IfcMember", "USERDEFINED"))
                rel(m.key, vk, "Đỡ / chịu lực", "Ván dong ghép lưng kẻ")
        if sol:
            ctype, name, zone, loc, _, _ = mem_meta[m.key]
            gk = f"GUOC-{m.key}"
            add(gk, "Đấu", f"Guốc trên {name[0].lower() + name[1:]}", zone, "Khung gỗ", loc, "Gỗ lim", GUESS, sol,
                {"Height": round(g_std)}, ("IfcMember", "USERDEFINED"))
            rel(m.key, gk, "Đỡ / chịu lực", "Guốc")

    # ── rui (dui): từ nóc / đường góc xuống diềm, chia đều 250 ───────────────────────────────
    rstep = 250.0
    rui_groups: dict[tuple, list] = {}

    def rui(group, x0, y0, x1, y1, main=True):
        if max(float(R.lift_at(x0, y0)), float(R.lift_at(x1, y1))) > 3:      # gần góc đao: rui cong theo mái
            t = np.unique(np.r_[np.linspace(0, 1, 6), 1 - np.geomspace(0.002, 0.3, 12)])
            xx, yy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            P = R.pt(xx, yy, -rui_h / 2 * kf, surf=R.main_z(yy) if main else None)
            V, F = sweep_vf(P, [(-rui_w / 2, -rui_h / 2), (rui_w / 2, -rui_h / 2), (rui_w / 2, rui_h / 2),
                                (-rui_w / 2, rui_h / 2)])
            rui_groups.setdefault(group, []).append(to_solid(V, F))
            return
        a = R.pt(x0, y0, -rui_h / 2 * kf, surf=R.main_z(y0) if main else None)
        b = R.pt(x1, y1, -rui_h / 2 * kf, surf=R.main_z(y1) if main else None)
        d = b - a
        rui_groups.setdefault(group, []).append(_box(a, b, rui_w, rui_h, (-d[1], d[0], 0)))
    nx = int(X0 / rstep) + 1
    for sg, sc_ in ((-1, "T"), (1, "S")):
        for i in range(-nx, nx):
            x = xm + (i + 0.5) * rstep
            u = abs(x - xm)
            if u > X0 - 60:
                continue
            g = (sc_, zone_x(x))
            if not hip or u <= ug:
                rui(g, x, sg * 1.0, x, sg * (Y0 - 40))
                continue
            if u <= ug + dg:
                rui(g, x, sg * 1.0, x, sg * (yk + dg - (u - ug)))
            wh = float(R.hip_w(u))
            if wh < Y0 - 120:
                rui(g, x, sg * wh, x, sg * (Y0 - 40))
    if hip:
        ny = int(Y0 / rstep) + 1
        for sgx, sc_ in ((-1, "L"), (1, "R")):
            for i in range(-ny, ny):
                y = (i + 0.5) * rstep
                w = abs(y)
                ua = ug + 0.6 * dg if w <= yk else float(R.hip_u(w))
                ub = X0 - 40
                if ua < ub - 120:
                    rui((sc_, 0 if sgx < 0 else nb - 1), xm + sgx * ua, y, xm + sgx * ub, y, main=False)
    slope_name = {"T": "mái trước", "S": "mái sau", "L": "mái chái trái", "R": "mái chái phải"}
    for (sc_, zone), sols in rui_groups.items():
        key = f"RUI-{sc_}-{zone + 1}"
        nm = f"Rui {slope_name[sc_]}" + (f" {zn[zone].lower()}" if sc_ in "TS" else "")
        add(key, "Rui", nm, zone, "Hệ mái", f"{zn[zone]}, {slope_name[sc_]}", "Gỗ lim", src_roof, sols,
            {"Width": rui_w, "Height": rui_h}, ("IfcMember", "RAFTER"))
        for hk_, kind, c0, a, b in purl:
            if hk_.startswith("HO-" + sc_) or (sc_ in "TS" and hk_.startswith("TL")):
                if comps[hk_].zone == zone or sc_ in "LR":
                    rel(hk_, key, "Đỡ / chịu lực", "Rui gác lên hoành")

    # ── tàu mái, lá mái ở diềm ───────────────────────────────────────────────────────────────
    def eave_line(patch, w_or_u, n=72):
        if patch in ("T", "S"):
            sg = -1 if patch == "T" else 1
            uc = float(R.main_half(w_or_u)) if hip else X0
            xx = xm + np.linspace(-uc, uc, n)
            yy = np.full(n, sg * w_or_u)
        else:
            sgx = -1 if patch == "L" else 1
            wc = float(R.hip_w(w_or_u))
            yy = np.linspace(-wc, wc, n)
            xx = np.full(n, xm + sgx * w_or_u)
        return xx, yy
    tdl = float(PR("tau_dao_len", 0.0)) if hip else 0.0   # >0: tàu đao rời, mỗi góc 2 tấm dọc hai diềm (XD KT:23)
    for patch in R.patches():
        zone = (nb // 2) if patch in "TS" else (0 if patch == "L" else nb - 1)
        tw, th = PR("tau_mai", (80.0, 230.0))           # tàu mái: ván đứng dày tw, cao th, vát mép trên
        lw, lt = PR("la_mai", (195.0, 40.0))            # lá mái: ván nằm rộng lw, dày lt
        tprof = [(-tw / 2, -th / 2), (tw / 2, -th / 2), (tw / 2, 0.32 * th), (0.1 * tw, th / 2), (-tw / 2, th / 2)]
        lprof = [(-lw / 2, -lt / 2), (lw / 2, -lt / 2), (lw / 2, lt / 2), (-lw / 2, lt / 2)]
        for kind, d_in, prof, dzc, ctype, mat in (
                ("tàu", 150, tprof, -rui_h * kf - th / 2, "Tàu mái", "Gỗ lim"),
                ("lá", 60, lprof, -lt / 2, "Tàu mái", "Gỗ lim")):
            pos = (Y0 if patch in "TS" else X0) - d_in
            xx, yy = eave_line(patch, pos)
            if kind == "tàu" and tdl > 0:              # tàu mái đoạn thẳng; hai đầu nhường cho tàu đao
                al = xx if patch in "TS" else yy
                a2 = np.linspace(al.min() + tdl, al.max() - tdl, 72)
                xx, yy = (a2, np.full_like(a2, yy[0])) if patch in "TS" else (np.full_like(a2, xx[0]), a2)
            X, Y, Z = R.deform(xx, yy, R.base(xx, yy) + dzc)
            V, F = sweep_vf(np.stack([X, Y, Z], -1), prof)
            key = f"{'TM' if kind == 'tàu' else 'LM'}-{patch}"
            nm = ("Tàu mái " if kind == "tàu" else "Lá mái ") + slope_name[patch]
            add(key, ctype, nm, zone, "Hệ mái", slope_name[patch].capitalize(), mat, src_roof, [to_solid(V, F)],
                {"Length": round(float(np.sum(np.linalg.norm(np.diff(np.stack([X, Y, Z], -1), axis=0), axis=1)))),
                 "Width": round(tw if kind == "tàu" else lw), "Height": round(th if kind == "tàu" else lt)},
                ("IfcMember", "USERDEFINED"))
        rel("TM-" + patch, "LM-" + patch, "Đỡ / chịu lực", "Soi rãnh")
        for m in mems:
            if m.style in ("bay", "kegoc"):
                ctype, name, zone2, *_ = mem_meta[m.key]
                Bp = m.B
                on = (patch in "TS" and abs(abs(Bp[1]) - (Y0 - 150)) < 5 and np.sign(Bp[1]) == (-1 if patch == "T" else 1)) or \
                     (patch in "LR" and abs(abs(Bp[0] - xm) - (X0 - 150)) < 5 and np.sign(Bp[0] - xm) == (-1 if patch == "L" else 1))
                if on:
                    rel(m.key, "TM-" + patch, "Đỡ / chịu lực", "Then tàu xuyên chốt")
        for g in [k for k in comps if k.startswith(f"RUI-{patch}-")]:
            rel("TM-" + patch, g, "Đỡ / chịu lực", "Chân dui")
        if tdl > 0:
            # tàu đao (XD KT:23, 8 cái): ván cong nối tiếp tàu mái, chiếu ngang tdl; gốc cao h0 rồi thắt, mũi nở,
            # mép dưới lượn vồng lên; hai tấm của một góc khuýp nhau thành âu tàu trên đầu kẻ góc, ghim chốt đứng
            hp = [float(v) for v in PR("tau_dao_h", (370, 220, 230, 290))]
            pos = (Y0 if patch in "TS" else X0) - 150
            xx, yy = eave_line(patch, pos, 3)
            al0, al1 = (xx[0], xx[-1]) if patch in "TS" else (yy[0], yy[-1])
            ff = np.linspace(0, 1, 40)
            hh = np.interp(ff, [0, 0.1, 0.4, 0.65, 1.0], [hp[0], hp[0], hp[1], hp[2], hp[3]])
            for end, a_end in ((-1, al0), (1, al1)):
                a_ = a_end - end * tdl * (1 - ff)
                px, py = (a_, np.full_like(a_, yy[0])) if patch in "TS" else (np.full_like(a_, xx[0]), a_)
                Xt, Yt, Zt = R.deform(px, py, R.base(px, py) - rui_h * kf)
                top3 = np.stack([Xt, Yt, Zt], -1)
                # mép dưới giữ theo mặt mái CHƯA vểnh: phần dâng đao là các tấm tàu chồng nối (KT:23: 370+220+230+290
                # ≈ độ vểnh + mũi), chân tàu gối lên đầu bẩy / đầu kẻ góc — không có tàu đao lơ lửng
                Zu = R.base(px, py) - rui_h * kf
                bot3 = np.stack([Xt, Yt, np.minimum(Zu, Zt) - hh], -1)
                V, F = board_vf(top3, bot3, tw)
                if patch in "TS":
                    cx, cy = ("trái", "L") if end < 0 else ("phải", "R")
                    cs, cn = ("T", "trước") if patch == "T" else ("S", "sau")
                else:
                    cx, cy = ("trái", "L") if patch == "L" else ("phải", "R")
                    cs, cn = ("T", "trước") if end < 0 else ("S", "sau")
                tk = f"TD-{cx[0].upper()}{cs}-{patch}"
                add(tk, "Tàu mái", f"Tàu đao góc {cn} {cx} ({slope_name[patch]})", zone, "Hệ mái",
                    f"Góc mái {cn} {cx}", "Gỗ lim", GUESS + " (kích thước theo bảng cấu kiện)", [to_solid(V, F)],
                    {"Length": round(tdl), "Height": round(float(np.max(top3[:, 2] - bot3[:, 2]))), "Width": round(tw)},
                    ("IfcMember", "USERDEFINED"))
                rel("TM-" + patch, tk, "Lắp ghép mộng", "Nối tàu mái – tàu đao (mộng bậc dài 400)")
                rel(f"KG-{cx[0].upper()}{cs}", tk, "Đỡ / chịu lực", "Âu tàu gác đầu kẻ góc, chốt đứng")
                rel(tk, "LM-" + patch, "Đỡ / chịu lực", "Soi rãnh")

    # ── ngói lót + ngói mũi hài theo từng mảng mái ───────────────────────────────────────────
    spec_store = {k: (bool(v) if k == "hip" else float(v)) for k, v in sp.items() if k in Roof.KEYS}
    for patch in R.patches():
        zone = (nb // 2) if patch in "TS" else (0 if patch == "L" else nb - 1)
        V, F = R.lot_vf(patch)
        add(f"NL-{patch}", "Ngói", f"Ngói lót (gạch màn) {slope_name[patch]}", zone, "Hệ mái",
            slope_name[patch].capitalize(), "Ngói lót", src_roof, [to_solid(V, F)], {"Height": sp["lot_h"]},
            ("IfcCovering", "ROOFING"))
        add(f"MAI-{patch}", "Ngói", f"Ngói mũi hài {slope_name[patch]}", zone, "Hệ mái", slope_name[patch].capitalize(),
            p.tile if hasattr(p, "tile") else "Ngói mũi hài", src_roof,
            [{"t": "tiles", "roof": spec_store, "patch": patch}], {"Height": round(sp["tile_h"] * 2)},
            ("IfcCovering", "ROOFING"))
        rel(f"NL-{patch}", f"MAI-{patch}", "Đỡ / chịu lực", "Lợp")
        for g in [k for k in comps if k.startswith(f"RUI-{patch}-")]:
            rel(g, f"NL-{patch}", "Đỡ / chịu lực", "")
        rel("LM-" + patch, f"MAI-{patch}", "Đỡ / chịu lực", "Đỡ hàng ngói diềm")

    # ── bờ nóc (có réo), con kìm; bờ giải gãy ở khúc nguyủnh rồi cong lên đầu đao ──────────────
    ztile = sp["lot_h"] * kf + sp["tile_h"] + 30
    Hbn = float(np.clip(0.1 * (sp["S0"] - p.floor), 450, 900))
    a = 0.32 * Hbn

    def ridge_prof(H, a_):
        return [(-a_, -s * a_ - 50), (a_, -s * a_ - 50), (a_, 0.18 * H), (0.8 * a_, 0.24 * H), (0.8 * a_, 0.86 * H),
                (0.66 * a_, H), (-0.66 * a_, H), (-0.8 * a_, 0.86 * H), (-0.8 * a_, 0.24 * H), (-a_, 0.18 * H)]
    Lbn = (ug + 0.6 * dg + 120) if hip else X0
    reo = min(260.0, 0.016 * Lbn)
    xx = xm + np.linspace(-Lbn, Lbn, 61)
    zz = sp["S0"] + ztile + reo * ((xx - xm) / Lbn) ** 2
    V, F = sweep_vf(np.stack([xx, np.zeros_like(xx), zz], -1), ridge_prof(Hbn, a))
    cz = nb // 2
    add("BN", "Bờ nóc", "Bờ nóc (có réo hai đầu)", cz, "Hệ mái", "Nóc mái", "Gạch – vữa", src_roof, [to_solid(V, F)],
        {"Length": round(2 * Lbn), "Height": round(Hbn), "Width": round(2 * a)}, ("IfcBuildingElementProxy", None))
    for sg in ("T", "S"):
        rel(f"MAI-{sg}", "BN", "Đỡ / chịu lực", "")

    def curl(origin, ex, H, w0, side_flip=1.0, n=26):
        """Đường xoắn trong mặt phẳng đứng (ex ngang ra ngoài, z lên): vươn ra, hất lên rồi cuộn vào."""
        ex = np.array([ex[0], ex[1], 0.0])
        ex /= np.linalg.norm(ex)
        ez = np.array([0, 0, 1.0])
        ca, cb = 0.35 * H, 0.55 * H
        phi0 = math.atan2(-cb, -ca)
        r0 = math.hypot(ca, cb)
        phis = np.linspace(phi0, phi0 + math.radians(330), n)
        rr = r0 * np.linspace(1, 0.25, n)
        pts = [np.asarray(origin) + ex * (ca + r * math.cos(f)) + ez * (cb + r * math.sin(f)) for r, f in zip(rr, phis)]
        prof = [(-w0 / 2, -w0 * 0.6), (w0 / 2, -w0 * 0.6), (w0 / 2, w0 * 0.6), (-w0 / 2, w0 * 0.6)]
        lat = np.cross(ez, ex)
        return sweep_vf(np.array(pts), prof, up=lat * side_flip, scales=np.linspace(1, 0.35, n))
    def scroll(origin, ex, H, w0, th0, th1, decay=2.2, n=40, taper=0.28):
        """Đường cuộn trong mặt phẳng đứng (ex ngang, z lên): hướng tiếp tuyến quay đều từ th0 → th1 (độ),
        bước ngắn dần (decay) nên ngọn cuộn chặt — dáng đao/kìm đắp vữa, không phải vòng tròn đều."""
        ex = np.array([ex[0], ex[1], 0.0])
        ex /= np.linalg.norm(ex)
        ez = np.array([0, 0, 1.0])
        t = np.linspace(0, 1, n)
        th = np.radians(th0 + (th1 - th0) * t)
        ds = np.exp(-decay * t)
        d2 = np.c_[np.cos(th) * ds, np.sin(th) * ds]
        q = np.vstack([[0, 0], np.cumsum(d2[:-1], 0)])
        q *= H / max(np.ptp(q[:, 1]), 1e-6)
        pts = np.asarray(origin, float) + q[:, :1] * ex + q[:, 1:] * ez
        k = np.linspace(0, 2 * np.pi, 11)[:-1]
        prof = [(0.5 * w0 * math.cos(a_), 0.36 * w0 * math.sin(a_)) for a_ in k]      # tiết diện bầu dục dẹt
        lat = np.cross(ez, ex)
        return sweep_vf(pts, prof, up=lat, scales=np.linspace(1, taper, n) ** 0.8)
    for sgx, sx in ((-1, "trái"), (1, "phải")):
        # con kìm: thân ngậm đầu bờ nóc (đầu quay vào giữa), đuôi vươn lên rồi cuộn ra ngoài
        zt = sp["S0"] + ztile + reo + 0.86 * Hbn
        xe = xm + sgx * Lbn
        head = np.array([[xe - sgx * 0.05 * Hbn, 0, zt], [xe - sgx * 0.7 * Hbn, 0, zt - 0.06 * Hbn]])
        Vh, Fh = sweep_vf(head, [(-1.15 * a, -0.42 * Hbn), (1.15 * a, -0.42 * Hbn), (1.15 * a, 0.2 * Hbn),
                                 (0.7 * a, 0.36 * Hbn), (-0.7 * a, 0.36 * Hbn), (-1.15 * a, 0.2 * Hbn)],
                          scales=[1.0, 0.72])
        Vt, Ft = scroll((xe - sgx * 0.12 * Hbn, 0, zt + 0.2 * Hbn), (sgx, 0), 1.05 * Hbn, 0.62 * Hbn, 96, -150,
                        decay=2.0, taper=0.3)
        V, F = merge([(Vh, Fh), (Vt, Ft)])
        add(f"KIM-{sx[0].upper()}", "Bờ nóc", f"Con kìm đầu bờ nóc {sx}", 0 if sgx < 0 else nb - 1, "Trang trí",
            "Đầu bờ nóc", "Gạch – vữa", GUESS, [to_solid(V, F)], {"Height": round(1.25 * Hbn)})
        rel("BN", f"KIM-{sx[0].upper()}", "Đỡ / chịu lực", "Gắn vữa")
    H2, a2 = 0.5 * Hbn, 0.5 * a
    for sgx, sx in ((-1, "trái"), (1, "phải")):
        for sg, sn in ((-1, "trước"), (1, "sau")):
            zc = 0 if sgx < 0 else nb - 1
            if hip:
                ua = ug + dg - 40
                wA = np.linspace(a, yk, 10)
                ptsA = [(xm + sgx * ua, sg * w, float(R.main_z(w)) + ztile) for w in wA]
                dstar = dg / (1 + s / sc)
                ws = np.linspace(yk + dstar, Y0, 22)
                us = R.hip_u(ws)
                X, Y, Z = R.deform(xm + sgx * us, sg * ws, R.base(xm + sgx * us, sg * ws) + ztile)
                path = np.array(ptsA + list(zip(X, Y, Z)))
            else:
                ws = np.linspace(a, Y0, 22)
                X, Y, Z = R.deform(np.full_like(ws, xm + sgx * (X0 - 60)), sg * ws,
                                   R.main_z(ws) + ztile)
                path = np.stack([X, Y, Z], -1)
            V, F = sweep_vf(path, ridge_prof(H2, a2))
            key = f"BG-{sx[0].upper()}{sn[0].upper()}"
            add(key, "Bờ nóc", ("Bờ giải " if hip else "Bờ chảy ") + f"góc {sn} {sx}", zc, "Hệ mái", f"Góc mái {sn} {sx}",
                "Gạch – vữa", src_roof, [to_solid(V, F)], {"Height": round(H2)})
            rel("BN", key, "Lắp ghép mộng", "Nối bờ")
            if not hip:
                continue
            tip = path[-1]
            dvec = (sgx * 0.70710678, sg * 0.70710678)
            sc_d = float(np.clip(sp["lift"] / 900, 0.5, 1.5))
            # đầu đao: nối tiếp bờ giải, hất vút lên gần thẳng đứng rồi cuộn ngược vào ở ngọn (TLB-Đ tr.100; CQT tr.85)
            V, F = scroll(tip + np.array([0, 0, 0.15 * H2]), dvec, 900 * sc_d, 0.55 * H2 + 70, 18, 215,
                          decay=1.9, taper=0.22)
            add(f"DAO-{sx[0].upper()}{sn[0].upper()}", "Đầu đao", f"Mũi đao góc {sn} {sx}", zc, "Trang trí",
                f"Góc mái {sn} {sx}", "Gạch – vữa", GUESS, [to_solid(V, F)], {"Height": round(900 * sc_d)})
            rel(key, f"DAO-{sx[0].upper()}{sn[0].upper()}", "Đỡ / chịu lực", "Đắp vữa đầu bờ giải")
            # tàu đao: ba lớp tàu cong chồng lên kẻ góc, dài dần lên trên, ghim chốt đứng
            if PR("tau_dao_len"):
                continue                               # đã dựng tàu đao rời dọc hai diềm (theo bảng cấu kiện)
            kg = f"KG-{sx[0].upper()}{sn[0].upper()}"
            m = next(mm for mm in mems if mm.key == kg)
            wst = max(wo - 500, yk + 200)
            taus = np.linspace(0, 1, 28)
            wsd = wst + (Y0 - wst) * taus
            usd = R.hip_u(wsd)
            xp, yp = xm + sgx * usd, sg * wsd
            X, Y, Zb = R.deform(xp, yp, R.base(xp, yp) - rui_h * kf)
            ex = np.array([m.dir[0], m.dir[1], 0.0])
            o = np.array([xp[0], yp[0], 0.0])
            sxy = (np.stack([X, Y], -1) - o[:2]) @ ex[:2]
            # chiều cao cả chồng tàu = từ mặt dưới rui xuống lưng kẻ góc; ngoài đầu kẻ thì thon dần ra mũi đao
            t_e = float(np.clip((abs(m.B[1]) - wst) / (Y0 - wst), 0.3, 0.98))
            t_hi = 1.0 if m.bend > 0 else 1.0 + 0.8 * m.e1 / m.L      # kẻ thẳng: lưng kẻ tiếp tục dốc ra đầu chạm
            kz = np.array([m.ztop(min(m.at((a_, b_))[0], t_hi)) for a_, b_ in zip(xp, yp)])
            H = Zb - kz
            He = float(np.interp(t_e, taus, H))
            out_ = taus > t_e
            H[out_] = He * (0.22 + 0.78 * ((1 - taus[out_]) / (1 - t_e)) ** 1.6)
            H = np.maximum(H, 120)
            ztop = Zb.copy()
            spans = ((0.0, 1.0), (0.22, min(1.0, t_e + 0.08)), (0.42, t_e + 0.02))      # lớp trên dài nhất
            fr = (0.42, 0.33, 0.25)
            for li, ((t0, t1), f_) in enumerate(zip(spans, fr), 1):
                sel = (taus >= t0 - 1e-9) & (taus <= t1 + 1e-9)
                ramp = np.clip((taus - t0) / 0.2, 0, 1) ** 0.7 if t0 > 0 else np.ones_like(taus)
                endr = np.clip((t1 - taus) / 0.06, 0.25, 1) if t1 < 1 else np.ones_like(taus)
                hgt = np.maximum(f_ * H * ramp * endr, 40)
                top_c = ztop[sel]
                bot_c = top_c - hgt[sel]
                poly = [(a_, b_) for a_, b_ in zip(sxy[sel], top_c)] + [(a_, b_) for a_, b_ in zip(sxy[sel][::-1], bot_c[::-1])]
                V, F = prism_vf(poly, o, ex, (0, 0, 1), 140)
                tk = f"TD-{sx[0].upper()}{sn[0].upper()}{li}"
                add(tk, "Tàu mái", f"Tàu đao lớp {li} góc {sn} {sx}", zc, "Hệ mái", f"Góc mái {sn} {sx}", "Gỗ lim",
                    GUESS, [to_solid(V, F)], {"Length": round(float(sxy[sel][-1] - sxy[sel][0])),
                                              "Height": round(float(hgt[sel].max())), "Width": 140},
                    ("IfcMember", "USERDEFINED"))
                ztop = np.where(sel, ztop - hgt, ztop)
            td = [f"TD-{sx[0].upper()}{sn[0].upper()}{li}" for li in (3, 2, 1)]
            for lo, hi in zip([kg] + td[:-1], td):
                rel(lo, hi, "Đỡ / chịu lực", "Hàng chốt đứng ghim các lớp tàu")
            for ptc in ("T" if sg < 0 else "S", "L" if sgx < 0 else "R"):
                rel(f"TD-{sx[0].upper()}{sn[0].upper()}1", "TM-" + ptc, "Lắp ghép mộng", "Nối tàu mái – tàu đao")

    # ── ván gió đầu hồi (mái có chái) / lá gió (mái hai dốc) ────────────────────────────────
    if hip:
        for sgx, sx in ((-1, "trái"), (1, "phải")):
            ut = ug + 0.6 * dg
            zb = float(R.chai_z(ut))
            ztop = sp["S0"] - rui_h * kf - 10
            wb = (ztop - zb) / s
            poly = [(-wb, zb), (wb, zb), (0, ztop)]
            V, F = prism_vf(poly, (xm + sgx * ut, 0, 0), (0, 1, 0), (0, 0, 1), 40)
            add(f"VG-{sx[0].upper()}", "Ván gió", f"Ván gió đầu hồi {sx}", 0 if sgx < 0 else nb - 1, "Hệ mái",
                f"Đầu hồi {sx}", "Gỗ lim", GUESS, [to_solid(V, F)], {"Width": round(2 * wb), "Height": round(ztop - zb)},
                ("IfcPlate", "USERDEFINED"))
            for k in (kL if sgx < 0 else kR,):
                rel(f"CD-{k + 1}P" if concentric else f"CD-{k + 1}", f"VG-{sx[0].upper()}", "Đỡ / chịu lực",
                    "Ván gió ghép vào vì hồi")
    else:
        for sgx, sx in ((-1, "trái"), (1, "phải")):
            for sg, sn in ((-1, "trước"), (1, "sau")):
                ws = np.linspace(0, Y0, 16)
                xx_ = np.full_like(ws, xm + sgx * (X0 - 15))
                X, Y, Z = R.deform(xx_, sg * ws, R.main_z(ws) - 100)
                V, F = sweep_vf(np.stack([X, Y, Z], -1), [(-15, -100), (15, -100), (15, 100), (-15, 100)])
                add(f"LG-{sx[0].upper()}{sn[0].upper()}", "Lá gió", f"Lá gió {sn} hồi {sx}", 0 if sgx < 0 else nb - 1,
                    "Hệ mái", f"Hồi {sx}", "Gỗ lim", GUESS, [to_solid(V, F)], {"Height": 200})

    # ── nền ───────────────────────────────────────────────────────────────────────────────
    mx = max(500.0, p.overhang * 0.7)
    thick = max(p.floor, 150)
    add("NEN", "Bó nền", "Nền và bó nền", cz, "Nền móng", "Toàn công trình", "Đá xanh", DRAWN + " (mặt bằng); "
        "cao độ " + (DRAWN.lower() if p.sources.get("floor") == DRAWN else GUESS.lower()),
        [_box((xs[0] - mx, 0, p.floor - thick / 2), (xs[-1] + mx, 0, p.floor - thick / 2),
              (ys[-1] - ys[0]) + 2 * mx, thick, (0, 1, 0))],
        {"Length": round(xs[-1] - xs[0] + 2 * mx), "Width": round(ys[-1] - ys[0] + 2 * mx)}, ("IfcSlab", "BASESLAB"))
    for (k, j) in cols:
        rel("NEN", f"DT-{k + 1}-{rl(j)}", "Đỡ / chịu lực", "")

    # ── hậu cung nối sau (mặt bằng chữ Đinh) ──────────────────────────────────────────────────
    if p.annex:
        from .annex import build_annex
        back = [j for j in range(nr) if ys[j] > 0 and sum(1 for k in range(nb + 1) if has(k, j)) > 2]
        build_annex(p, dict(add=add, rel=rel, R=R, sp=sp, GUESS=GUESS, DRAWN=DRAWN, zone_conn=nb, zone_rear=nb + 1,
                            attach_row=max(back) if back else nr - 1, col_radii=_col_radii, box=_box, cyl=_cyl, beam=_beam, plinth=_plinth, dau=_dau_solid))
    build.info = {"n_hoanh": n_hoanh, "slope": s, "slope_chai": sc, "eave": sp["eave"], "lift": sp["lift"],
                  "hip": hip, "assets": len(comps)}
    return zn, list(comps.values())
