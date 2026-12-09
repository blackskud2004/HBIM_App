"""Hàm cao độ mái — một hàm duy nhất điều khiển mọi cấu kiện mái (ngói, rui, hoành, tàu mái, bờ, đao, kẻ).

Mặt chuẩn = mặt lớp ngói lót (đỉnh rui). Mặt cắt mái là ĐƯỜNG THẲNG từ nóc xuống diềm (không gãy kiểu
举架 Trung Hoa). Độ cong chỉ nằm ở mép và bờ: diềm võng giữa – vểnh hai đầu, góc đao hất lên và đua ra.

Mái có chái (n_chai > 0) là mái bốn phía kiểu đình Bắc Bộ:
  - hai mái chính dốc s từ nóc (w = 0) xuống diềm (w = Y0);
  - mái chái dốc sc, bắt đầu từ cao độ mái tại hàng cột quân (w = yk) trên vì hồi (u = ug), xuống diềm hồi (u = X0);
  - phần trên vì hồi (|w| < yk, trên cao độ cột quân) là đầu hồi tam giác (ván gió);
  - bờ giải: xuống theo mép đầu hồi tới hàng cột quân (khúc nguyủnh), rồi chéo theo đường góc tới đầu đao.
    Khi bề rộng chái = khoảng hàng cột tương ứng, đường góc đi đúng qua cột quân góc và các cột góc ngoài.
Toạ độ: u = |x − xm| (dọc nhà, từ tim gian giữa), w = |y| (ngang nhà, từ tim nóc).
"""
from __future__ import annotations

import math

import numpy as np

from .geom import grid_slab_vf, merge


class Roof:
    KEYS = ("xm", "ug", "yk", "S0", "s", "sc", "X0", "Y0", "uo", "wo", "lift", "out", "p", "hip", "dg",
            "rui_h", "lot_h", "tile_h", "course", "tile_w")

    def __init__(self, spec: dict):
        self.spec = dict(spec)
        for k in self.KEYS:
            setattr(self, k, spec[k])
        self.kf = math.sqrt(1 + self.s ** 2)

    # ── mặt chuẩn (chưa biến dạng) ──────────────────────────────────────────────────────────
    def main_z(self, w):
        return self.S0 - self.s * np.abs(w)

    def chai_z(self, u):
        return self.S0 - self.s * self.yk - self.sc * (np.abs(u) - self.ug)

    def base(self, x, y):
        u, w = np.abs(np.asarray(x, float) - self.xm), np.abs(np.asarray(y, float))
        m = self.main_z(w)
        if not self.hip:
            return m
        return np.where(u > self.ug, np.minimum(m, self.chai_z(u)), m)

    def hip_w(self, u):
        """Nửa bề rộng mái chái tại u (đường góc)."""
        return self.yk + (np.abs(u) - self.ug) * self.sc / self.s

    def hip_u(self, w):
        return self.ug + (np.abs(w) - self.yk) * self.s / self.sc

    def main_half(self, w):
        """Nửa chiều dài mái chính tại w (gồm phần lá gió đua qua đầu hồi khi w < yk)."""
        w = np.abs(np.asarray(w, float))
        if not self.hip:
            return np.full_like(w, self.X0)
        d = w - self.yk
        return np.where(d <= 0, self.ug + self.dg, self.ug + np.maximum(self.dg - d, d * self.s / self.sc))

    # ── biến dạng mép: võng diềm, vểnh và đua góc đao ──────────────────────────────────────
    def _q(self, x, y):
        u, w = np.abs(np.asarray(x, float) - self.xm), np.abs(np.asarray(y, float))
        ew = np.clip((w - self.wo) / max(self.Y0 - self.wo, 1), 0, 1) ** 2
        eu = np.clip((u - self.uo) / max(self.X0 - self.uo, 1), 0, 1) ** 2
        sa = np.clip(u / self.X0, 0, 1) ** self.p
        sb = np.clip(w / self.Y0, 0, 1) ** self.p if self.hip else np.zeros_like(w)
        qa, qb = ew * sa, eu * sb
        return qa, qb, qa + qb - qa * qb

    def deform(self, x, y, z):
        x, y, z = (np.asarray(v, float) for v in (x, y, z))
        qa, qb, q = self._q(x, y)
        return (x + np.sign(x - self.xm) * self.out * qb, y + np.sign(y) * self.out * qa, z + self.lift * q)

    def lift_at(self, x, y):
        return self.lift * self._q(x, y)[2]

    def pt(self, x, y, dz=0.0, surf=None):
        """Điểm trên mặt chuẩn (đã biến dạng) dời đứng dz (dz theo pháp tuyến × kf nếu muốn)."""
        x, y = np.asarray(x, float), np.asarray(y, float)
        z = self.base(x, y) if surf is None else surf
        X, Y, Z = self.deform(x, y, z + dz)
        return np.stack([X, Y, Z], axis=-1)

    # ── các mảng mái: tham số (t, v) → (x, y) ─────────────────────────────────────────────────
    def patches(self):
        return ["T", "S"] + (["L", "R"] if self.hip else [])

    def patch_xy(self, patch, t, v):
        t, v = np.asarray(t, float), np.asarray(v, float)
        if patch in ("T", "S"):
            sg = -1 if patch == "T" else 1
            w = v * self.Y0
            half = self.main_half(w)
            return self.xm + (2 * t - 1) * half, sg * w, self.main_z(w)
        sg = -1 if patch == "L" else 1
        u0 = self.ug + self.dg * 0.6
        u = u0 + v * (self.X0 - u0)
        half = self.hip_w(u)
        return self.xm + sg * u, (2 * t - 1) * half, self.chai_z(u)

    def patch_len(self, patch, v):
        """Chiều dài đường ngang của mảng tại v (để chia số viên ngói)."""
        x, y, _ = self.patch_xy(patch, np.array([0.0, 1.0]), np.array([v, v]))
        return float(math.hypot(x[1] - x[0], y[1] - y[0]))

    def patch_span(self, patch):
        return self.Y0 if patch in ("T", "S") else self.X0 - (self.ug + self.dg * 0.6)

    # ── ngói ─────────────────────────────────────────────────────────────────────────────────
    def lot_vf(self, patch, nt=None, nv=None):
        """Lớp ngói lót (gạch màn): tấm kín dày lot_h trên mặt chuẩn."""
        span = self.patch_span(patch)
        nv = nv or max(6, int(span / 350) + 1)
        nt = nt or max(6, int(self.patch_len(patch, 1.0) / 600) + 1)
        v = np.linspace(0, 1, nv)[:, None] * np.ones((1, nt))
        t = np.ones((nv, 1)) * np.linspace(0, 1, nt)[None, :]
        x, y, z = self.patch_xy(patch, t, v)
        top = np.stack(self.deform(x, y, z + self.lot_h * self.kf), -1)
        bot = np.stack(self.deform(x, y, z), -1)
        return grid_slab_vf(top, bot)

    def tiles_vf(self, patch, fine=True):
        """Ngói mũi hài: từng hàng ngói xếp chồng (hàng trên phủ hàng dưới), mép dưới mỗi hàng là các
        mũi hài tròn. fine=False: hàng ngói phẳng (cho IFC, nhẹ)."""
        span = self.patch_span(patch)
        nc = max(4, int(round(span / self.course)))
        dv = 1.0 / nc
        base_off = (self.lot_h + 4) * self.kf
        step = self.tile_h
        bump = np.array([0.0, 0.72, 1.0, 0.72]) if fine else np.array([0.0])
        parts = []
        for k in range(nc):
            v0, v1 = k * dv, (k + 1) * dv
            L = self.patch_len(patch, v1)
            ntile = max(2, int(math.ceil(L / self.tile_w))) if fine else max(2, int(math.ceil(L / 2500)))
            ns = len(bump) * ntile + 1
            t = np.linspace(0, 1, ns)
            b = np.tile(bump, ntile + 1)[:ns]
            rv = 0.42 * dv if fine else 0.0
            vb = np.minimum(v1 + rv * b, 1.0 + 0.35 * dv)
            x0, y0, z0 = self.patch_xy(patch, t, np.full(ns, v0))
            x1, y1, z1 = self.patch_xy(patch, t, vb)
            top = np.stack(self.deform(x0, y0, z0 + base_off), -1)
            bt = np.stack(self.deform(x1, y1, z1 + base_off + step), -1)
            bb = np.stack(self.deform(x1, y1, z1 + base_off), -1)
            V = np.vstack([top, bt, bb])
            F = []
            for j in range(ns - 1):
                a, c = j, j + 1
                F += [(a, ns + c, c), (a, ns + a, ns + c),
                      (ns + a, 2 * ns + c, ns + c), (ns + a, 2 * ns + a, 2 * ns + c)]
            parts.append((V, np.array(F)))
        return merge(parts)
