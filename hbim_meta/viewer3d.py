"""Tab Mô hình 3D: hiển thị mô hình HBIM của công trình, tô màu theo loại / nguồn số liệu / độ đầy đủ /
hư hỏng; bấm vào cấu kiện để xem và mở hồ sơ."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

from . import qa
from . import render_style as RS
from .drawing2d.mesh import asset_mesh

TYPE_COLOR = {"Cột cái": "#4e2a10", "Cột quân": "#5d3a1a", "Cột hiên": "#6d4a2a", "Câu đầu": "#8d5a2b",
              "Kèo": "#9c6b3c", "Trụ trốn": "#7b4f2a", "Xà nách": "#a0743f", "Xà thượng": "#a67c45",
              "Xà dọc": "#a67c45", "Thượng lương": "#c0392b", "Hoành": "#b08850", "Ngói": "#b5543a",
              "Đá tảng": "#8e8e8e", "Bó nền": "#cfc6b4", "Kẻ": "#8a5a2e", "Bẩy": "#8a5a2e", "Đấu": "#6b4423",
              "Đầu dư": "#7d4b22", "Con chồng": "#946238", "Rui": "#a8814f", "Tàu mái": "#7a4f28",
              "Ván gió": "#5a3a1e", "Lá gió": "#5a3a1e", "Bờ nóc": "#8f857a", "Đầu đao": "#8f857a", "Xà đai": "#a67c45",
              "Tường hồi": "#d9cdb8", "Tường bao": "#e2d8c6", "Cổ diêm": "#7a4f28",
              "Cột trốn": "#6a4224", "Xà lòng": "#a0743f", "Cọc báng": "#6b4423", "Ván dong": "#9a6a3a"}
MODES = ["Chân thực (vật liệu, nắng)", "Theo loại cấu kiện", "Theo nguồn số liệu", "Theo độ đầy đủ thông tin", "Theo hư hỏng"]
# hướng nhìn chuẩn như Revit: tên → hướng từ tâm tới camera, hướng lên (X dọc nhà, Y ngang nhà: −Y là mặt trước)
VIEWS = {"Phối cảnh": ((-0.55, -0.75, 0.30), (0, 0, 1)), "Trên xuống": ((0, 0, 1), (0, 1, 0)),
         "Mặt trước": ((0, -1, 0), (0, 0, 1)), "Mặt sau": ((0, 1, 0), (0, 0, 1)),
         "Mặt bên trái": ((-1, 0, 0), (0, 0, 1)), "Mặt bên phải": ((1, 0, 0), (0, 0, 1))}
# mặt cắt: tên → (trục, hướng giữ lại, hướng nhìn tự chọn, vị trí mặc định theo tỉ lệ khoảng bao)
CUTS = {"Không cắt": None,
        "Mặt bằng (cắt theo cao độ)": (2, -1, "Trên xuống", 0.45),
        "Cắt ngang nhà (qua vì kèo)": (0, 1, "Mặt bên trái", 0.5),
        "Cắt dọc nhà": (1, 1, "Mặt trước", 0.5)}


def model_files(db) -> dict[str, Path]:
    """building_id → tệp .hbim3d.json mới nhất."""
    out = {}
    for f in db.rows("digital_file", '"FileName" LIKE ?', ("%.hbim3d.json",), order='"CreatedAt"'):
        p = db.file_path(f["URI"])
        if p is not None and p.exists():
            try:
                b = json.loads(p.read_text(encoding="utf-8")).get("building")
            except Exception:
                continue
            if b and db.get("building", b):          # bỏ mô hình của công trình đã xoá
                out[b] = p
    return out


def _mat_name(db, aid):
    for lk in db.rows("asset_material", '"AssetID"=?', (aid,)):
        m = db.get("material", lk.get("MaterialID"))
        if m:
            return m.get("MaterialName") or ""
    return ""


def colored_meshes(db, path: Path, mode: str):
    """[(asset_id, mesh, màu, độ trong)] — tách khỏi giao diện để kiểm thử không cần OpenGL."""
    m = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for aid, a in m["assets"].items():
        mesh = asset_mesh(a["solids"])
        if mesh is None:
            continue
        rec = db.get("asset", aid)
        if mode == MODES[0]:
            mat = a.get("mat") or _mat_name(db, aid)
            col = "mat:" + RS.material_key(a.get("type", ""), mat, a.get("name", ""))
        elif mode == MODES[2]:
            src = (rec or {}).get("DataSource") or a.get("source", "")
            col = "#2e7d32" if str(src).startswith("Bản vẽ") or src == "Đo đạc" else "#ef8f00"
        elif mode == MODES[3]:
            s = qa.asset_completeness(db, rec)[0] if rec else 0
            col = "#2e7d32" if s >= 85 else "#c9a227" if s >= 60 else "#c62828"
        elif mode == MODES[4]:
            sev = [d["Severity"][0] for d in db.rows("damage", '"AssetID"=?', (aid,))] if rec else []
            mx = max(sev) if sev else "0"
            col = {"0": "#bdbdbd", "1": "#fdd835", "2": "#fb8c00", "3": "#e53935", "4": "#8e0000"}[mx]
        else:
            col = TYPE_COLOR.get(a.get("type"), "#7a5230")
        out.append((aid, mesh, col, a.get("type") == "Ngói"))
    return out


class Viewer3D(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.plotter = None
        self.actors = {}
        self.sel = None
        self.actors, self._amb, self._outline = {}, {}, None
        v = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(lambda *_: self.reload())
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.currentIndexChanged.connect(lambda *_: self.reload())
        self.roof = QCheckBox("Mái trong suốt")
        self.roof.setChecked(False)
        self.roof.toggled.connect(lambda *_: self.reload())
        self.hide_roof = QCheckBox("Ẩn mái")
        self.hide_roof.toggled.connect(lambda *_: self.reload())
        bar.addWidget(QLabel("Công trình:"))
        bar.addWidget(self.combo, 1)
        bar.addWidget(QLabel("Tô màu:"))
        bar.addWidget(self.mode)
        bar.addWidget(self.roof)
        bar.addWidget(self.hide_roof)
        rb = QPushButton("Toàn cảnh")
        rb.clicked.connect(lambda: self.plotter and (self.plotter.reset_camera(), self._fit(), self.plotter.render()))
        bar.addWidget(rb)
        v.addLayout(bar)
        # hướng nhìn chuẩn + chiếu song song + mặt cắt kéo trượt (xem kết cấu như bản vẽ mặt bằng / mặt cắt)
        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel("Hướng nhìn:"))
        for name in VIEWS:
            b = QPushButton(name)
            b.clicked.connect(lambda _=False, n=name: self.set_view(n))
            bar2.addWidget(b)
        self.ortho = QCheckBox("Chiếu song song (như bản vẽ)")
        self.ortho.toggled.connect(lambda *_: self._apply_projection())
        bar2.addWidget(self.ortho)
        bar2.addSpacing(16)
        bar2.addWidget(QLabel("Mặt cắt:"))
        self.cut = QComboBox()
        self.cut.addItems(list(CUTS))
        self.cut.currentIndexChanged.connect(lambda *_: self._cut_changed())
        bar2.addWidget(self.cut)
        self.cut_pos = QSlider(Qt.Horizontal)
        self.cut_pos.setRange(0, 1000)
        self.cut_pos.setEnabled(False)
        self.cut_pos.valueChanged.connect(lambda *_: self._apply_clip())
        bar2.addWidget(self.cut_pos, 1)
        self.cut_lbl = QLabel("")
        self.cut_lbl.setMinimumWidth(110)
        bar2.addWidget(self.cut_lbl)
        v.addLayout(bar2)
        self.view_name = "Phối cảnh"
        self.bounds = None
        self.host = QVBoxLayout()
        v.addLayout(self.host, 1)
        info = QHBoxLayout()
        self.info = QLabel("Bấm vào một cấu kiện để xem thông tin.")
        self.info.setTextFormat(Qt.RichText)
        self.open_btn = QPushButton("Mở hồ sơ cấu kiện")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(lambda: self.sel and self.win.open_record("asset", self.sel))
        info.addWidget(self.info, 1)
        info.addWidget(self.open_btn)
        v.addLayout(info)
        self.realistic_scene = True
        self.placeholder = QLabel("Chưa có mô hình 3D. Dùng “Nhập bản vẽ → HBIM” để dựng mô hình từ bản vẽ 2D.")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.host.addWidget(self.placeholder)

    def _ensure_plotter(self):
        if self.plotter is None:
            from pyvistaqt import QtInteractor
            self.plotter = QtInteractor(self)
            self.plotter.set_background("#f4efe6")
            self.host.addWidget(self.plotter.interactor)
            # chọn cấu kiện: bộ chọn riêng thay enable_mesh_picking (dung sai 2,5 % đường chéo cửa sổ và bắn khi
            # NHẤN chuột → bắt nhầm cấu kiện bên cạnh / đổi chọn mỗi lần xoay). Ở đây: chỉ khi bấm-nhả không kéo,
            # tia đi qua đúng điểm ảnh, chỉ xét các cấu kiện đang hiện (bỏ mái khi mái trong suốt)
            from vtkmodules.vtkRenderingCore import vtkCellPicker
            self._picker = vtkCellPicker()
            self._picker.SetTolerance(0.0005)
            self._picker.PickFromListOn()
            self._press = None
            self.plotter.iren.add_observer("LeftButtonPressEvent", self._on_press)
            self.plotter.iren.add_observer("LeftButtonReleaseEvent", self._on_release)
        self.placeholder.setVisible(False)

    def refresh_list(self):
        if not self.win.db:
            return
        cur = self.combo.currentData()
        self.files = model_files(self.win.db)
        self.combo.blockSignals(True)
        self.combo.clear()
        for b, p in self.files.items():
            rec = self.win.db.get("building", b)
            self.combo.addItem(self.win.db.title("building", b) if rec else b, b)
        i = self.combo.findData(cur)
        self.combo.setCurrentIndex(i if i >= 0 else self.combo.count() - 1)
        self.combo.blockSignals(False)

    def show_building(self, bid):
        self.refresh_list()
        i = self.combo.findData(bid)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        self.reload()

    def reload(self):
        b = self.combo.currentData()
        if not b or b not in getattr(self, "files", {}):
            return
        self._ensure_plotter()
        pl = self.plotter
        pl.clear()
        self.actors, self._amb, self._outline = {}, {}, None
        lo, hi = [float("inf")] * 3, [float("-inf")] * 3
        real = self.mode.currentText() == MODES[0]
        occ, floors = [], []
        for aid, mesh, col, is_roof in colored_meshes(self.win.db, self.files[b], self.mode.currentText()):
            bx = mesh.bounds
            lo = [min(lo[i], bx[2 * i]) for i in range(3)]
            hi = [max(hi[i], bx[2 * i + 1]) for i in range(3)]
            if real:
                occ.append(mesh)
                if col == "mat:stone" and bx[1] - bx[0] > 4000 and bx[3] - bx[2] > 4000:     # khối nền
                    floors.append((bx[0], bx[2], bx[1], bx[3], bx[5]))
            if is_roof and self.hide_roof.isChecked():
                continue
            op = 0.45 if (is_roof and self.roof.isChecked()) else 1.0
            if col.startswith("mat:"):
                key = col[4:]
                act = pl.add_mesh(RS.prepare(mesh, key), opacity=op, pickable=True, **RS.mesh_kwargs(key))
            else:
                act = pl.add_mesh(mesh, color=col, opacity=op, smooth_shading=False, pickable=True)
            if is_roof and op < 1.0:
                act.SetPickable(False)                 # mái trong suốt: bấm xuyên qua mái chọn khung bên dưới
            self.actors[act] = aid
            self._amb[act] = (act.prop.GetAmbient(), act.prop.GetAmbientColor())
        self.bounds = (lo, hi) if lo[0] < hi[0] else None
        self._scene(real, occ, floors, b)
        pl.add_axes()
        self._apply_clip(render=False)
        self._apply_projection(render=False)
        self.set_view(self.view_name)
        if self.sel:
            self.highlight(self.sel)

    def _scene(self, real, occ, floors, b):
        """Chế độ chân thực: trời, nắng, sân gạch, bóng; chế độ khác: nền phẳng, đèn mặc định như trước."""
        pl = self.plotter
        if real and self.bounds is not None:
            try:
                key = (str(self.files[b]), self.files[b].stat().st_mtime, self.hide_roof.isChecked())
            except OSError:
                key = None
            RS.setup_scene(pl, self.bounds, occluders=occ if self.realistic_scene else (), floors=floors,
                           cache_key=key)
        else:
            pl.set_background("#f4efe6")
            pl.remove_all_lights()
            pl.enable_lightkit()

    # ── hướng nhìn, chiếu song song, mặt cắt ────────────────────────────────────────────────
    def set_view(self, name):
        self.view_name = name
        pl = self.plotter
        if pl is None or self.bounds is None:
            return
        lo, hi = self.bounds
        c = [(lo[i] + hi[i]) / 2 for i in range(3)]
        d = max(hi[i] - lo[i] for i in range(3)) * 2.5
        (dx, dy, dz), up = VIEWS[name]
        n = (dx * dx + dy * dy + dz * dz) ** 0.5
        pl.camera_position = [(c[0] + d * dx / n, c[1] + d * dy / n, c[2] + d * dz / n), tuple(c), up]
        pl.reset_camera()
        self._fit()
        pl.render()

    def _fit(self):
        """Phóng vừa khung theo hộp bao thực (reset_camera của VTK dùng mặt cầu bao nên mô hình bé)."""
        import numpy as np
        pl = self.plotter
        if pl is None or self.bounds is None:
            return
        cam = pl.camera
        lo, hi = self.bounds
        P = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        f = np.array(cam.focal_point)
        vd = f - np.array(cam.position)
        vd /= np.linalg.norm(vd)
        up = np.array(cam.up)
        up = up - vd * up.dot(vd)
        up /= np.linalg.norm(up)
        rt = np.cross(vd, up)
        w = np.ptp((P - f) @ rt)
        h = np.ptp((P - f) @ up)
        W, H = pl.window_size
        asp = max(W, 1) / max(H, 1)
        half = 0.55 * max(h, w / asp)
        if cam.parallel_projection:
            cam.parallel_scale = half
        else:
            ang = np.radians(cam.view_angle) / 2
            dist = half / np.tan(ang) + 0.5 * np.ptp((P - f) @ vd)
            cam.position = tuple(f - vd * dist)
        pl.reset_camera_clipping_range()

    def _apply_projection(self, render=True):
        if self.plotter is None:
            return
        if self.ortho.isChecked():
            self.plotter.enable_parallel_projection()
        else:
            self.plotter.disable_parallel_projection()
        if render:
            self.plotter.reset_camera()
            self._fit()
            self.plotter.render()

    def _cut_changed(self):
        spec = CUTS[self.cut.currentText()]
        self.cut_pos.setEnabled(spec is not None)
        if spec is not None:
            self.cut_pos.blockSignals(True)
            self.cut_pos.setValue(int(spec[3] * 1000))
            self.cut_pos.blockSignals(False)
            self.ortho.setChecked(True)
            self._apply_clip(render=False)
            self.set_view(spec[2])
        else:
            self._apply_clip()

    def cut_value(self):
        """Toạ độ mặt cắt (mm) theo vị trí thanh trượt, hoặc None khi không cắt."""
        spec = CUTS[self.cut.currentText()]
        if spec is None or self.bounds is None:
            return None
        ax = spec[0]
        lo, hi = self.bounds[0][ax], self.bounds[1][ax]
        return lo + (hi - lo) * self.cut_pos.value() / 1000

    def _apply_clip(self, render=True):
        if self.plotter is None:
            return
        spec = CUTS[self.cut.currentText()]
        val = self.cut_value()
        plane = None
        if val is not None:
            from vtkmodules.vtkCommonDataModel import vtkPlane
            ax, keep = spec[0], spec[1]
            plane = vtkPlane()
            o, nrm = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
            o[ax], nrm[ax] = val, float(keep)
            plane.SetOrigin(*o)
            plane.SetNormal(*nrm)
            self.cut_lbl.setText(("cao độ " if ax == 2 else "X = " if ax == 0 else "Y = ") + f"{val / 1000:+.2f} m")
        else:
            self.cut_lbl.setText("")
        for act in self.actors:
            mp = act.GetMapper()
            mp.RemoveAllClippingPlanes()
            if plane is not None:
                mp.AddClippingPlane(plane)
        if render:
            self.plotter.render()

    def _event_pos(self):
        return tuple(self.plotter.iren.interactor.GetEventPosition())   # observer nhận style, không phải interactor

    def _on_press(self, *_):
        self._press = self._event_pos()

    def _on_release(self, *_):
        if self._press is None:
            return
        (x0, y0), (x, y) = self._press, self._event_pos()
        self._press = None
        if abs(x - x0) + abs(y - y0) <= 4:             # bấm, không phải kéo xoay / dời
            self.pick_at(x, y)

    def pick_at(self, x, y):
        """Chọn cấu kiện dưới điểm ảnh (x, y) (toạ độ VTK, gốc dưới-trái). Trả AssetID hoặc None."""
        pl = self.plotter
        if pl is None or not self.actors:
            return None
        pk = self._picker
        pk.InitializePickList()
        for act in self.actors:
            if act.GetVisibility() and act.GetPickable():
                pk.AddPickList(act)
        if not pk.Pick(x, y, 0, pl.renderer):
            return None
        aid = self.actors.get(pk.GetActor())
        if aid:
            self.highlight(aid)
        return aid

    def _picked(self, actor):
        aid = self.actors.get(actor)
        if aid:
            self.highlight(aid)

    def highlight(self, aid):
        db = self.win.db
        rec = db.get("asset", aid) if db else None
        if not rec or not self.plotter:
            return
        sel_act = None
        for act, a in self.actors.items():
            amb, col = self._amb.get(act, (0.0, (1.0, 1.0, 1.0)))
            act.prop.SetAmbient(amb)                   # trả lại vật liệu gốc (chế độ chân thực có ambient riêng)
            act.prop.SetAmbientColor(*col)
            if a == aid:
                act.prop.SetAmbient(0.9)
                act.prop.SetAmbientColor(1.0, 0.85, 0.1)
                sel_act = act
        if self._outline is not None:
            self.plotter.remove_actor(self._outline, render=False)
            self._outline = None
        if sel_act is not None:                        # viền sáng quanh cấu kiện chọn: thấy rõ cả khi có vân gỗ
            import pyvista as pv
            m = pv.wrap(sel_act.GetMapper().GetInput())
            try:
                edges = m.extract_feature_edges(feature_angle=35, boundary_edges=True, manifold_edges=False)
                self._outline = self.plotter.add_mesh(edges, color="#ffb000", line_width=3, pickable=False,
                                                      reset_camera=False, lighting=False, name="_sel_outline")
            except Exception:
                self._outline = None
        self.sel = aid
        score, missing = qa.asset_completeness(db, rec)
        dmg = db.rows("damage", '"AssetID"=?', (aid,))
        self.info.setText(f"<b>{rec['AssetID']}</b> — {rec['TraditionalName']} · {rec['ComponentType']} · "
                          f"{rec.get('Location') or ''} · nguồn: {rec.get('DataSource') or '—'} · "
                          f"đầy đủ {score:.0f}% · hư hỏng: {len(dmg)}")
        self.open_btn.setEnabled(True)
        self.plotter.render()
