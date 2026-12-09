"""Hộp thoại Nhập bản vẽ (PDF / DXF / DWG / ảnh) → phân tích → kiểm tra tham số → tạo HBIM cơ bản."""
from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF, Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHeaderView, QTableWidget, QTableWidgetItem, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                               QGraphicsScene, QGraphicsView, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSpinBox, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from .db import MetaDB
from .drawing2d.analyze import ROLES, Analysis, analyze, merge_analyses
from .drawing2d.frame import COL_TYPES, DRAWN, GUESS, FrameParams
from .drawing2d import batch
from .drawing2d.generate import generate_hbim
from .drawing2d.reader import Drawing2D, pdf_page_count, read_any
from .schema import BY_KEY

OK_BG, GUESS_BG = "#e3f4e1", "#fff1d6"


def _nums(s: str) -> list[float]:
    out = []
    for part in s.replace(";", ",").split(","):
        part = part.strip().replace(" ", "")
        if part:
            out.append(float(part))
    return out


class Preview(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QBrush(QColor("white")))

    def wheelEvent(self, ev):
        s = 1.2 if ev.angleDelta().y() > 0 else 1 / 1.2
        self.scale(s, s)

    def show_drawing(self, d: Drawing2D | None, a: Analysis | None):
        sc = self.scene()
        sc.clear()
        if d is None:
            return
        if d.image is not None:
            img = np.ascontiguousarray(d.image)
            h, w = img.shape
            qi = QImage(img.data, w, h, w, QImage.Format_Grayscale8).copy()
            pm = sc.addPixmap(QPixmap.fromImage(qi))
            pm.setPos(0, -h)
            pm.setOpacity(0.6)
        thin = QPen(QColor("#9a9a9a"))
        thin.setCosmetic(True)
        thin.setWidthF(0.6)
        L = d.lines if len(d.lines) <= 40000 else d.lines[np.random.default_rng(0).choice(len(d.lines), 40000, False)]
        if d.image is None:
            for x1, y1, x2, y2 in L:
                sc.addLine(x1, -y1, x2, -y2, thin)
            for x, y, r in d.circles:
                sc.addEllipse(x - r, -y - r, 2 * r, 2 * r, thin)
            tf = QFont("Segoe UI", 10)
            for t in d.texts[:3000]:
                it = sc.addSimpleText(t.s, tf)
                br = it.boundingRect()
                k = max(t.h, 1e-6) / max(br.height(), 1e-6) * 1.25
                it.setScale(k)
                it.setPos(t.x - br.width() * k / 2, -t.y - br.height() * k / 2)
                it.setBrush(QBrush(QColor("#555")))
        if a is not None:
            red = QPen(QColor("#d32f2f"))
            red.setCosmetic(True)
            red.setWidthF(2.2)
            for x, y, r, ix, iy in a.columns:
                sc.addEllipse(x - r, -y - r, 2 * r, 2 * r, red)
            if a.columns:
                blue = QPen(QColor("#1565c0"))
                blue.setCosmetic(True)
                blue.setStyle(Qt.DashDotLine)
                blue.setWidthF(1.2)
                xs = [c[0] for c in a.columns]
                ys = [c[1] for c in a.columns]
                pad = 0.12 * max(max(xs) - min(xs), max(ys) - min(ys), 1)
                x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
                f = QFont("Segoe UI", 9)
                f.setBold(True)
                for i, v in enumerate(a.axes_draw):
                    if a.transposed:
                        sc.addLine(x0, -v, x1, -v, blue)
                        t = sc.addSimpleText(str(i + 1), f)
                        t.setPos(x0, -v)
                    else:
                        sc.addLine(v, -y0, v, -y1, blue)
                        t = sc.addSimpleText(str(i + 1), f)
                        t.setPos(v, -y0)
                    t.setBrush(QBrush(QColor("#1565c0")))
                    t.setFlag(t.GraphicsItemFlag.ItemIgnoresTransformations)
                for j, v in enumerate(a.rows_draw):
                    if a.transposed:
                        sc.addLine(v, -y0, v, -y1, blue)
                        t = sc.addSimpleText(chr(65 + j), f)
                        t.setPos(v, -y0)
                    else:
                        sc.addLine(x0, -v, x1, -v, blue)
                        t = sc.addSimpleText(chr(65 + j), f)
                        t.setPos(x0, -v)
                    t.setBrush(QBrush(QColor("#1565c0")))
                    t.setFlag(t.GraphicsItemFlag.ItemIgnoresTransformations)
            green = QPen(QColor("#2e7d32"))
            green.setCosmetic(True)
            green.setWidthF(2)
            for v, t in a.elevations:
                hh = max(t.h, 1e-6)
                sc.addRect(QRectF(t.x - 2.5 * hh, -t.y - 0.8 * hh, 5 * hh, 1.6 * hh), green)
        r = sc.itemsBoundingRect()
        self.resetTransform()
        self.fitInView(r.adjusted(-r.width() * 0.03, -r.height() * 0.03, r.width() * 0.03, r.height() * 0.03),
                       Qt.KeepAspectRatio)


class AnalyzeWorker(QThread):
    """Phân tích hàng loạt trong luồng nền (bên trong dùng nhiều tiến trình) để giao diện không bị treo."""
    result = Signal(int, object, object)

    def __init__(self, jobs, parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self.stop = False

    def run(self):
        batch.run_jobs(self.jobs, lambda i, a, err: self.result.emit(i, a, err), lambda: self.stop)


class ImportDrawingDialog(QDialog):
    def __init__(self, db: MetaDB, parent=None, path: str | None = None):
        super().__init__(parent)
        self.db = db
        self.entries: list[dict] = []          # {path, page, drawing, analysis}
        self.analysis: Analysis | None = None    # kết quả gộp mọi bản vẽ
        self.result = None
        self.setWindowTitle("Nhập bản vẽ 2D → tạo HBIM cơ bản")
        self.resize(1500, 960)
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        b = QPushButton("＋ Thêm bản vẽ…")
        b.setToolTip("Chọn một hay nhiều tệp: PDF (mỗi trang là một bản vẽ), DXF, DWG, ảnh scan")
        b.clicked.connect(self.pick)
        rm = QPushButton("Bỏ bản vẽ đã chọn")
        rm.clicked.connect(self.remove_selected)
        go = QPushButton("Phân tích tất cả")
        go.setProperty("role", "primary")
        go.clicked.connect(lambda: self.run_analysis())
        self._busy_widgets = [b, rm, go]
        self._worker = None
        self._dcache: dict = {}                 # nét vẽ của vài trang xem gần nhất (đọc lại khi cần)
        top.addWidget(QLabel("<b>Bản vẽ của công trình</b> — mặt bằng, mặt cắt, mặt đứng (thêm được nhiều tệp, "
                             "app đọc hết rồi gộp lại):"))
        top.addStretch()
        top.addWidget(b)
        top.addWidget(rm)
        top.addWidget(go)
        v.addLayout(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Bản vẽ", "Trang", "Tỉ lệ 1:", "Vai trò", "Kết quả đọc"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(90)
        self.table.currentCellChanged.connect(lambda r, *_: self._show_entry(r))
        sp = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview()
        lv.addWidget(self.preview, 3)
        leg = QLabel("<span style='color:#d32f2f'>● cột nhận được</span> &nbsp; <span style='color:#1565c0'>— · trục</span>"
                     " &nbsp; <span style='color:#2e7d32'>▭ cao độ đọc được</span> &nbsp; (lăn chuột để phóng to, kéo để di chuyển)")
        leg.setTextFormat(Qt.RichText)
        lv.addWidget(leg)
        self.notes = QTextBrowser()
        lv.addWidget(self.notes, 1)
        sp.addWidget(left)
        sp.addWidget(self._form())
        sp.setSizes([950, 550])
        vs = QSplitter(Qt.Vertical)            # kéo được ranh giới giữa danh sách bản vẽ và phần dưới
        vs.addWidget(self.table)
        vs.addWidget(sp)
        vs.setStretchFactor(1, 1)
        vs.setSizes([170, 760])
        v.addWidget(vs, 1)
        bot = QHBoxLayout()
        self.status = QLabel("Thêm các bản vẽ rồi bấm “Phân tích tất cả”. Cũng có thể nhập tay tham số ở bên phải.")
        bot.addWidget(self.status, 1)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setFormat("%v / %m trang")
        self.progress.hide()
        self.stop_btn = QPushButton("Dừng")
        self.stop_btn.hide()
        self.stop_btn.clicked.connect(self.stop_analysis)
        bot.addWidget(self.progress)
        bot.addWidget(self.stop_btn)
        mk = QPushButton("Tạo HBIM")
        mk.setProperty("role", "primary")
        mk.clicked.connect(self.create)
        self._busy_widgets.append(mk)          # không tạo HBIM khi đang phân tích dở
        cl = QPushButton("Đóng")
        cl.clicked.connect(self.reject)
        bot.addWidget(mk)
        bot.addWidget(cl)
        v.addLayout(bot)
        self.set_params(FrameParams(), {})
        if path:
            self.add_files([path] if isinstance(path, (str, Path)) else list(path))

    # ── biểu mẫu tham số ──────────────────────────────────────────────────────────────────
    def _form(self):
        area = QScrollArea()
        area.setWidgetResizable(True)
        host = QWidget()
        v = QVBoxLayout(host)
        g = QGroupBox("Công trình")
        f = QFormLayout(g)
        self.new_site = QRadioButton("Di tích mới")
        self.old_site = QRadioButton("Thêm vào di tích có sẵn")
        bg = QButtonGroup(self)
        bg.addButton(self.new_site)
        bg.addButton(self.old_site)
        self.site_name = QLineEdit()
        self.site_type = QComboBox()
        self.site_type.addItems(list(BY_KEY["site"].f("HeritageType").choices))
        self.site_combo = QComboBox()
        for s in self.db.rows("site"):
            self.site_combo.addItem(self.db.title("site", s), s["SiteID"])
        self.old_site.setEnabled(self.site_combo.count() > 0)
        self.new_site.setChecked(True)
        self.building = QLineEdit()
        f.addRow(self.new_site)
        f.addRow("Tên di tích", self.site_name)
        f.addRow("Loại hình", self.site_type)
        f.addRow(self.old_site)
        f.addRow("Di tích", self.site_combo)
        f.addRow("Tên công trình", self.building)
        v.addWidget(g)
        g = QGroupBox("Mặt bằng (mm) — xanh: đọc từ bản vẽ, cam: suy đoán")
        f = QFormLayout(g)
        self.e_bays = QLineEdit()
        self.e_bays.setToolTip("Khoảng cách giữa các trục dọc nhà, từ trái sang phải, cách nhau bằng dấu phẩy")
        self.e_chai = QSpinBox()
        self.e_chai.setRange(0, 3)
        self.e_rows = QLineEdit()
        self.e_rows.setToolTip("Khoảng cách giữa các hàng cột ngang nhà (trước → sau)")
        self.e_types = QLineEdit()
        self.e_types.setToolTip("Loại cột theo từng hàng: Cột hiên / Cột quân / Cột cái")
        self.e_diams = QLineEdit()
        f.addRow("Khoảng gian", self.e_bays)
        f.addRow("Số chái mỗi bên", self.e_chai)
        f.addRow("Khoảng hàng cột", self.e_rows)
        f.addRow("Loại cột theo hàng", self.e_types)
        f.addRow("Đường kính cột theo hàng", self.e_diams)
        v.addWidget(g)
        g = QGroupBox("Cao độ (mm, ±0 = sân)")
        f = QFormLayout(g)
        self.e_floor = QLineEdit()
        self.e_h = {t: QLineEdit() for t in COL_TYPES}
        self.e_ridge = QLineEdit()
        self.e_over = QLineEdit()
        self.e_eave = QLineEdit()
        self.e_eave.setToolTip("Cao độ mép mái (diềm) ở giữa nhà, đọc trên mặt cắt / mặt đứng. Để trống = tự tính "
                               "theo độ dốc mái chuẩn (≈ 0,62).")
        self.e_lift = QLineEdit()
        self.e_lift.setToolTip("Độ vểnh đầu đao ở góc mái (mm). Để trống = tự (đình có chái ≈ 12% chiều cao mái).")
        self.e_plinth = QCheckBox("Dựng đá tảng chân cột")
        f.addRow("Mặt nền", self.e_floor)
        for t in COL_TYPES:
            f.addRow(f"Đầu {t.lower()}", self.e_h[t])
        f.addRow("Nóc (thượng lương)", self.e_ridge)
        f.addRow("Độ đua mái", self.e_over)
        f.addRow("Mép mái (diềm)", self.e_eave)
        f.addRow("Độ vểnh đầu đao", self.e_lift)
        f.addRow(self.e_plinth)
        v.addWidget(g)
        hint = QLabel("App dựng theo một hàm cao độ mái: cột thót trên chân tảng, câu đầu, đầu dư, chồng rường, "
                      "thượng lương, kẻ ngồi, bẩy, kẻ chái, kẻ góc, đấu, guốc, xà, hoành (số hoành không là bội số "
                      "của 4), rui, tàu mái, lá mái, tàu đao, ngói lót, ngói mũi hài, bờ nóc có réo, con kìm, bờ giải, "
                      "mũi đao, ván gió đầu hồi. Có chái → mái bốn phía. Phần không có trên bản vẽ được ghi nguồn "
                      "“Suy đoán theo kiểu thức” (LOK1) để đối chiếu sau.")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        v.addWidget(hint)
        v.addStretch()
        area.setWidget(host)
        return area

    def _paint(self, w, src):
        w.setStyleSheet(f"background:{OK_BG if src == DRAWN else GUESS_BG}")
        w.setToolTip(("Đọc từ bản vẽ" if src == DRAWN else "Suy đoán theo kiểu thức — hãy kiểm tra") +
                     (("\n" + w.toolTip()) if w.toolTip() and "\n" not in w.toolTip() else ""))

    def set_params(self, p: FrameParams, src: dict):
        self.base = p
        fmt = lambda xs: ", ".join(f"{x:.0f}" for x in xs)
        self.site_name.setText(p.site_name if p.site_name != "Di tích mới" else (
            Path(self.entries[0]["path"]).stem.replace("_", " ") if self.entries else "Di tích mới"))
        i = self.site_type.findText(p.heritage_type)
        self.site_type.setCurrentIndex(max(i, 0))
        self.building.setText(p.building_name)
        self.e_bays.setText(fmt(p.bays))
        self.e_chai.setValue(p.n_chai)
        self.e_rows.setText(fmt(p.rows))
        self.e_types.setText(", ".join(p.row_types))
        self.e_diams.setText(fmt(p.row_diams))
        self.e_floor.setText(f"{p.floor:.0f}")
        for t in COL_TYPES:
            self.e_h[t].setText(f"{p.heights.get(t, 0):.0f}")
            self.e_h[t].setEnabled(t in p.row_types)
        self.e_ridge.setText(f"{p.ridge:.0f}")
        self.e_over.setText(f"{p.overhang:.0f}")
        self.e_eave.setText(f"{p.eave:.0f}" if p.eave else "")
        self.e_lift.setText(f"{p.dao_lift:.0f}" if p.dao_lift >= 0 else "")
        self.e_plinth.setChecked(p.plinths)
        g = lambda k: src.get(k, GUESS)
        for w, k in ((self.e_bays, "bays"), (self.e_rows, "rows"), (self.e_types, "rows"), (self.e_diams, "row_diams"),
                     (self.e_floor, "floor"), (self.e_ridge, "ridge"), (self.e_over, "overhang"), (self.e_chai, "n_chai"),
                     (self.e_eave, "eave")):
            self._paint(w, g(k))
        for t in COL_TYPES:
            self._paint(self.e_h[t], g(f"h:{t}"))

    def params(self) -> FrameParams:
        p = copy.deepcopy(self.base)
        p.site_name = self.site_name.text().strip() or "Di tích mới"
        p.heritage_type = self.site_type.currentText()
        p.building_name = self.building.text().strip() or "Toà chính"
        old_shape = (len(p.bays), len(p.rows))
        p.bays = _nums(self.e_bays.text())
        p.rows = _nums(self.e_rows.text())
        p.n_chai = self.e_chai.value()
        p.row_types = [s.strip() for s in self.e_types.text().split(",") if s.strip()]
        bad = [t for t in p.row_types if t not in COL_TYPES]
        if bad:
            raise ValueError(f"Loại cột không hợp lệ: {', '.join(bad)} (dùng: {', '.join(COL_TYPES)})")
        p.row_diams = _nums(self.e_diams.text())
        p.floor = float(self.e_floor.text() or 0)
        for t in COL_TYPES:
            if self.e_h[t].text().strip():
                p.heights[t] = float(self.e_h[t].text())
        p.ridge = float(self.e_ridge.text())
        p.overhang = float(self.e_over.text() or 900)
        p.eave = float(self.e_eave.text()) if self.e_eave.text().strip() else 0.0
        p.dao_lift = float(self.e_lift.text()) if self.e_lift.text().strip() else -1.0
        p.plinths = self.e_plinth.isChecked()
        if (len(p.bays), len(p.rows)) != old_shape:
            p.missing = []                       # lưới đã đổi → bỏ danh sách vị trí thiếu cột
        # trường người dùng đã sửa so với kết quả phân tích → coi như đã xác nhận theo bản vẽ
        b = self.base
        for k, new, old in (("bays", p.bays, b.bays), ("rows", p.rows, b.rows), ("row_diams", p.row_diams, b.row_diams),
                            ("floor", p.floor, b.floor), ("ridge", p.ridge, b.ridge), ("eave", p.eave, b.eave),
                            ("overhang", p.overhang, b.overhang)):
            if new != old:
                p.sources[k] = DRAWN
        for t in COL_TYPES:
            if p.heights.get(t) != b.heights.get(t):
                p.sources[f"h:{t}"] = DRAWN
        return p

    # ── danh sách bản vẽ ──────────────────────────────────────────────────────────────────
    def pick(self):
        start = str(Path(self.entries[-1]["path"]).parent) if self.entries else ""
        ps, _ = QFileDialog.getOpenFileNames(self, "Chọn bản vẽ (giữ Ctrl để chọn nhiều tệp)", start,
                                             "Bản vẽ (*.pdf *.dxf *.dwg *.png *.jpg *.jpeg *.tif *.tiff);;Tất cả (*)")
        if ps:
            self.add_files(ps)
            self.run_analysis()

    def add_files(self, paths):
        for f in paths:
            f = str(f)
            pages = [None]
            if f.lower().endswith(".pdf"):
                try:
                    pages = list(range(pdf_page_count(f)))
                except Exception:
                    pages = [0]
            for pg in pages:
                if any(e["path"] == f and e["page"] == pg for e in self.entries):
                    continue
                self.entries.append({"path": f, "page": pg, "analysis": None, "scale": None})
                self._add_row(self.entries[-1])

    def _add_row(self, e):
        r = self.table.rowCount()
        self.table.insertRow(r)
        it = QTableWidgetItem(Path(e["path"]).name)
        it.setToolTip(e["path"])
        self.table.setItem(r, 0, it)
        self.table.setItem(r, 1, QTableWidgetItem("" if e["page"] is None else str(e["page"] + 1)))
        sc = QComboBox()
        sc.setEditable(True)
        sc.addItems(["Tự động", "50", "100", "200", "20", "25", "75", "150", "250"])
        sc.setToolTip("Tỉ lệ — chỉ cần với PDF / ảnh scan; DXF/DWG dùng đơn vị trong tệp")
        self.table.setCellWidget(r, 2, sc)
        ro = QComboBox()
        ro.addItems(list(ROLES))
        ro.setToolTip("Tự nhận: app đoán từ nội dung bản vẽ. “Bỏ qua”: không dùng bản vẽ này")
        ro.currentIndexChanged.connect(lambda *_: self._remerge())
        self.table.setCellWidget(r, 3, ro)
        self.table.setItem(r, 4, QTableWidgetItem("chưa phân tích"))

    def remove_selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
            del self.entries[r]
        self._dcache.clear()
        self._remerge()

    def _scale(self, r):
        t = self.table.cellWidget(r, 2).currentText().strip()
        return int(t) if t.isdigit() else None

    def _role(self, r):
        return self.table.cellWidget(r, 3).currentText()

    def set_role(self, r, role):
        self.table.cellWidget(r, 3).setCurrentText(role)

    def _label(self, e):
        return Path(e["path"]).name + (f" (trang {e['page'] + 1})" if e["page"] is not None else "")

    def _drawing(self, r):
        e = self.entries[r]
        k = (e["path"], e["page"])
        if k not in self._dcache:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self._dcache[k] = read_any(e["path"], e["page"] or 0)
            finally:
                QApplication.restoreOverrideCursor()
            while len(self._dcache) > 4:
                self._dcache.pop(next(iter(self._dcache)))
        return self._dcache[k]

    def _show_entry(self, r):
        if 0 <= r < len(self.entries) and self.entries[r]["analysis"] is not None:
            try:
                self.preview.show_drawing(self._drawing(r), self.entries[r]["analysis"])
            except Exception as ex:
                self.status.setText(f"Không xem trước được: {ex}")

    @staticmethod
    def _summary(a):
        return a.role + (f" · {len(a.columns)} cột" if a.ok else "") + \
            (f" · {len(a.elevations)} cao độ" if a.elevations else "")

    def run_analysis(self, block: bool = False):
        """Phân tích các bản vẽ chưa phân tích (hoặc đã đổi tỉ lệ). block=True: chạy xong mới trả về."""
        if not self.entries:
            QMessageBox.information(self, "Nhập bản vẽ", "Hãy thêm ít nhất một bản vẽ.")
            return
        if self._worker is not None:
            return
        jobs = []
        for r, e in enumerate(self.entries):
            if self._role(r) == "Bỏ qua":
                if e["analysis"] is None:
                    self.table.item(r, 4).setText("— bỏ qua —")
                continue
            sc = self._scale(r)
            if e["analysis"] is None or e.get("scale") != sc:
                e["scale"], e["analysis"] = sc, None
                self.table.item(r, 4).setText("đang chờ…")
                jobs.append((r, e["path"], e["page"], sc))
        self._errors = []
        if not jobs:
            self._remerge()
            return
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        if block:
            batch.run_jobs(jobs, self._on_result)
            self._on_done()
            return
        for w in self._busy_widgets:
            w.setEnabled(False)
        self.progress.show()
        self.stop_btn.show()
        self.status.setText(f"Đang đọc {len(jobs)} bản vẽ / trang song song trên {batch.workers()} nhân CPU…")
        self._worker = AnalyzeWorker(jobs, self)
        self._worker.result.connect(self._on_result)
        self._worker.finished.connect(self._on_done)
        self._worker.start()

    def stop_analysis(self):
        if self._worker is not None:
            self._worker.stop = True
            self.status.setText("Đang dừng…")

    def _on_result(self, r, a, err):
        if r >= len(self.entries):
            return
        e = self.entries[r]
        e["analysis"] = a
        if err:
            self._errors.append(f"{self._label(e)}: {err}")
        it = self.table.item(r, 4)
        it.setText(f"✘ {err}" if err else self._summary(a))
        role = a.role if a else ""
        it.setForeground(QColor("#2e7d32" if "Mặt bằng" in role else "#1565c0" if ("Mặt cắt" in role or "Mặt đứng" in role)
                                else "#c62828" if err else "#888"))
        self.progress.setValue(self.progress.value() + 1)

    def _on_done(self):
        stopped = self._worker is not None and self._worker.stop
        if self._worker is not None:
            self._worker.wait()
            self._worker.deleteLater()
            self._worker = None
        for w in self._busy_widgets:
            w.setEnabled(True)
        self.progress.hide()
        self.stop_btn.hide()
        for r, e in enumerate(self.entries):
            if e["analysis"] is None and self.table.item(r, 4).text() == "đang chờ…":
                self.table.item(r, 4).setText("chưa phân tích (đã dừng)")
        self._remerge()
        if stopped:
            self.status.setText("Đã dừng — kết quả hiện có đã được gộp. Bấm “Phân tích tất cả” để đọc tiếp phần còn lại.")
        if self._errors:
            QMessageBox.warning(self, "Có bản vẽ không đọc được", "\n".join(self._errors[:30]))

    def done(self, code):
        if self._worker is not None:            # đóng hộp thoại khi đang phân tích → dừng luồng nền
            self._worker.stop = True
            self._worker.wait(5000)
        super().done(code)

    def _remerge(self):
        items = [(self._label(e), e["analysis"], self._role(r), r)
                 for r, e in enumerate(self.entries) if e["analysis"] is not None]
        if not any(role != "Bỏ qua" for _, _, role, _ in items):
            self.analysis = None
            self.notes.clear()
            self.preview.show_drawing(None, None)
            return
        a = merge_analyses([(n, an, ro) for n, an, ro, _ in items])
        self.analysis = a
        a.params.site_name = Path(self.entries[0]["path"]).stem.replace("_", " ")
        self.set_params(a.params, a.params.sources)
        # xem trước bản vẽ đã dùng làm mặt bằng (hoặc bản đầu tiên)
        grid_from = next((n for n in a.notes if n.startswith("✔ Lưới cột lấy từ: ")), "")[len("✔ Lưới cột lấy từ: "):]
        row = next((r for n, _, ro, r in items if n == grid_from), next(r for _, _, ro, r in items if ro != "Bỏ qua"))
        self.table.blockSignals(True)
        self.table.selectRow(row)
        self.table.blockSignals(False)
        self._show_entry(row)
        col = lambda s: "#2e7d32" if s.startswith("✔") else "#b26a00" if s.startswith("⚠") else \
            "#c62828" if s.startswith("✘") else "#555"
        self.notes.setHtml("".join(f"<div style='color:{col(n)};margin:2px 0'>{n}</div>" for n in a.notes))
        n_use = sum(1 for _, _, ro, _ in items if ro != "Bỏ qua")
        roles = [an.role if ro == "Tự nhận" else ro for _, an, ro, _ in items if ro != "Bỏ qua"]
        cnt = lambda k: sum(1 for x in roles if k in x)
        other = sum(1 for x in roles if not any(k in x for k in ("Mặt bằng", "Mặt cắt", "Mặt đứng")))
        self.status.setText((f"Đã gộp {n_use} bản vẽ ({cnt('Mặt bằng')} mặt bằng, {cnt('Mặt cắt')} mặt cắt, "
                             f"{cnt('Mặt đứng')} mặt đứng, {other} khác) — kiểm tra / sửa tham số (ô cam là suy đoán) "
                             "rồi bấm “Tạo HBIM”." if a.ok else
                             "Chưa nhận ra lưới cột — nhập tay tham số rồi bấm “Tạo HBIM”."))

    def sources(self) -> list[dict]:
        out = []
        for r, e in enumerate(self.entries):
            role = self._role(r)
            if role == "Bỏ qua" or not Path(e["path"]).exists():
                continue
            if role == "Tự nhận":
                role = e["analysis"].role if e["analysis"] else "Bản vẽ"
            # trang thực sự dùng để dựng (lưới cột / cao độ); nhập tay không phân tích → coi như dùng
            used = self.analysis.used.get(self._label(e), []) if self.analysis else None
            out.append({"path": e["path"], "page": e["page"], "role": role, "used": used})
        return out

    def create(self):
        try:
            p = self.params()
        except ValueError as e:
            QMessageBox.warning(self, "Tham số chưa hợp lệ", str(e))
            return
        errs = p.validate()
        if errs:
            QMessageBox.warning(self, "Tham số chưa hợp lệ", "\n".join(errs))
            return
        site = self.site_combo.currentData() if self.old_site.isChecked() else None
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.result = generate_hbim(self.db, p, self.sources(), site,
                                        notes=self.analysis.notes if self.analysis else ["Nhập tay tham số"])
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Không tạo được HBIM", str(e))
            return
        QApplication.restoreOverrideCursor()
        r = self.result
        QMessageBox.information(self, "Đã tạo HBIM",
                                f"Công trình {r['building']}: {r['assets']} cấu kiện trong {len(r['zones'])} gian/chái "
                                f"({', '.join(r['zones'])}).\n{r['drawn']} cấu kiện lấy vị trí từ bản vẽ, còn lại suy đoán "
                                f"theo kiểu thức.\n\nMô hình IFC: {r.get('ifc', '—')}")
        self.accept()
