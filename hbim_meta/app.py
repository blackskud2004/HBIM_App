"""HBIM Metadata — cửa sổ chính."""
from __future__ import annotations

import html
import math
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QPointF, QSettings, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QKeySequence, QPainter, QPen,
                           QStandardItem, QStandardItemModel)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSizePolicy, QSplitter, QTableView, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTextBrowser, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from . import exchange, qa, theme as T
from .db import MetaDB
from .forms import RecordDialog
from .viewer3d import Viewer3D
from .sample import build_sample
from .schema import BY_KEY, GOV_COLS, GOV_LABELS, GROUPS, HIERARCHY, TABLES

APP = "HBIM Metadata"
VERSION = "1.0"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "data" / "metadata"

GROUP_COLORS = ["#7a2e12", "#9c4a1a", "#b8860b", "#2e7d32", "#1565c0", "#00838f", "#6d4c41", "#c62828",
                "#6a1b9a", "#ad1457", "#455a64", "#283593", "#37474f"]
TABLE_COLOR = {t.key: GROUP_COLORS[GROUPS.index(t.group)] for t in TABLES}
ICON = {"project": "📁", "site": "🏛", "building": "🏠", "zone": "▦", "system": "⚙", "asset": "▮",
        "component_face": "◧"}


def item(text, data=None, color=None):
    it = QStandardItem("" if text is None else str(text))
    it.setEditable(False)
    if data is not None:
        it.setData(data, Qt.UserRole)
    if color:
        it.setForeground(QBrush(QColor(color)))
    return it


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


# ═══════════════════════════════════════════════════════════════════════════════════════════
class RecordView(QWidget):
    """Hồ sơ một bản ghi: thông tin + các phần liên kết (mọi bảng tham chiếu tới nó)."""

    def __init__(self, win: "MainWindow"):
        super().__init__()
        self.win = win
        self.table = self.rid = None
        v = QVBoxLayout(self)
        bar = QHBoxLayout()
        v.setContentsMargins(12, 10, 12, 10)
        self.back = QToolButton()
        self.back.setObjectName("back")
        self.back.setText("‹ Quay lại")
        self.back.setToolTip("Quay lại bản ghi trước")
        self.back.clicked.connect(win.go_back)
        self.crumb = QLabel()
        self.crumb.setTextFormat(Qt.RichText)
        self.crumb.setOpenExternalLinks(False)
        self.crumb.linkActivated.connect(self._crumb)
        bar.addWidget(self.back)
        bar.addWidget(self.crumb, 1)
        for txt, fn in (("Sửa", self.edit), ("Thêm cấp con", self.add_child), ("Xoá", self.remove),
                        ("Xuất hồ sơ", self.export_dossier), ("Sơ đồ liên kết", lambda: win.show_graph())):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            bar.addWidget(b)
            if txt == "Sửa":
                T.set_role(b, "primary")
            if txt == "Xoá":
                T.set_role(b, "danger")
            if txt == "Thêm cấp con":
                self.child_btn = b
            if txt == "Xuất hồ sơ":
                self.dossier_btn = b
        v.addLayout(bar)
        sp = QSplitter(Qt.Vertical)
        self.info = QTextBrowser()
        self.info.document().setDefaultStyleSheet(T.DOC_CSS)
        self.info.document().setDocumentMargin(14)
        self.info.setOpenLinks(False)
        self.info.anchorClicked.connect(self._link)
        sp.addWidget(self.info)
        self.sections = QTabWidget()
        sp.addWidget(self.sections)
        sp.setSizes([330, 420])
        v.addWidget(sp, 1)

    def _crumb(self, href):
        t, rid = href.split(":", 1)
        self.win.open_record(t, rid)

    def _link(self, url: QUrl):
        s = url.toString()
        if s.startswith("rec:"):
            _, t, rid = s.split(":", 2)
            self.win.open_record(t, rid)
        else:
            QDesktopServices.openUrl(url)

    # ── hiển thị ──────────────────────────────────────────────────────────────────────────
    def show_record(self, table, rid):
        db = self.win.db
        rec = db.get(table, rid)
        self.table, self.rid = table, rid
        self.sections.clear()
        if not rec:
            self.info.setHtml(f"<p>Không tìm thấy {html.escape(str(rid))}</p>")
            self.crumb.setText("")
            return
        t = BY_KEY[table]
        e = html.escape
        chain = db.ancestors(table, rid) if (t.hier or table == "asset") else [(table, rec)]
        parts = []
        for i, (ct, r) in enumerate(chain):
            pk = e(str(r[BY_KEY[ct].pk]))
            if i == len(chain) - 1:
                parts.append(f"<b style='color:{T.TEXT}'>{pk}</b>")
            else:
                parts.append(f"<a href='{ct}:{pk}' style='color:{T.MUTED};text-decoration:none'>{pk}</a>")
        self.crumb.setText(f" <span style='color:{T.FAINT}'>›</span> ".join(parts))
        self.crumb.setToolTip(" › ".join(f"{BY_KEY[ct].label} {r[BY_KEY[ct].pk]}" for ct, r in chain))
        self.child_btn.setVisible(table in HIERARCHY[:-1])
        self.dossier_btn.setVisible(table == "asset")
        tc = TABLE_COLOR[table]
        h = [f"<p style='margin:0 0 4px 0'>{T.pill(e(t.label.upper()), tc)} &nbsp;"
             f"<span class='muted'>Nhóm metadata {e(t.group)}</span></p>",
             f"<h2>{e(db.title(table, rec))}</h2>"]
        if table == "asset":
            score, missing = qa.asset_completeness(db, rec)
            col = T.score_color(score)
            h.append(f"<p style='margin:6px 0 4px 0'>{T.pill(f'Độ đầy đủ {score:.0f}%', col)}"
                     + (f" &nbsp;<span class='muted'>thiếu: {e(', '.join(missing))}</span>" if missing else "") + "</p>")
        h.append("<table width='100%' cellspacing=0 cellpadding=6 style='border-collapse:collapse;margin-top:8px'>")
        for f in t.fields:
            v = rec.get(f.name)
            if v in (None, ""):
                val = "<span class='faint'>—</span>"
            elif f.type == "fk":
                val = f"<a href='rec:{f.fk}:{e(str(v))}'>{e(db.title(f.fk, v))}</a>"
            elif f.type == "path":
                val = f"<a href='{QUrl.fromLocalFile(str(v)).toString()}'>{e(str(v))}</a>"
            else:
                val = e(fmt(v)).replace("\n", "<br>")
            h.append(f"<tr><td width='32%' style='color:{T.MUTED};border-bottom:1px solid {T.BORDER}'>{e(f.label)}</td>"
                     f"<td style='border-bottom:1px solid {T.BORDER}'>{val}</td></tr>")
        if t.gov:
            h.append(f"<tr><td colspan=2 style='color:{T.FAINT};padding-top:10px'>"
                     + " · ".join(f"{GOV_LABELS[c]}: {e(str(rec.get(c) or '—'))}" for c in GOV_COLS) + "</td></tr>")
        h.append("</table>")
        self.info.setHtml("".join(h))
        self._build_sections(table, rid)

    def _build_sections(self, table, rid):
        db = self.win.db
        refs = []
        for t in TABLES:
            for f in t.fields:
                if f.type == "fk" and f.fk == table:
                    refs.append((t, f))
        same = Counter(t.key for t, _ in refs)
        for t, f in refs:
            if t.link:
                a, ca, b, cb = t.link
                other, other_col = (b, cb) if f.name == ca else (a, ca)
                if other_col == f.name:
                    continue
                label = BY_KEY[other].label
            else:
                label = t.label + (f" ({f.label.lower()})" if same[t.key] > 1 else "")
                if t.key == table == "asset":
                    label = "Cấu kiện con"
            rows = db.rows(t.key, f'"{f.name}"=?', (rid,))
            w = SectionWidget(self.win, t.key, f.name, rid, rows)
            self.sections.addTab(w, f"{label} ({len(rows)})")
        # chứng cứ / can thiệp còn có thể trỏ qua khoá phụ (DamageID, InterventionID) — đã nằm trong refs
        hist = QTableWidget()
        logs = db.history(table, rid)
        hist.setColumnCount(4)
        hist.setHorizontalHeaderLabels(["Thời điểm", "Người", "Hành động", "Thay đổi"])
        hist.setRowCount(len(logs))
        for i, lg in enumerate(logs):
            for j, v in enumerate((lg["At"], lg["User"], lg["Action"], (lg["After"] or lg["Before"] or "")[:300])):
                hist.setItem(i, j, QTableWidgetItem(v or ""))
        hist.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.sections.addTab(hist, f"Lịch sử chỉnh sửa ({len(logs)})")
        for i in range(self.sections.count()):           # mở sẵn phần liên kết đầu tiên có dữ liệu
            if not self.sections.tabText(i).endswith("(0)"):
                self.sections.setCurrentIndex(i)
                break

    # ── thao tác ──────────────────────────────────────────────────────────────────────────
    def edit(self):
        if not self.table:
            return
        d = RecordDialog(self.win.db, self.table, self.rid, parent=self)
        if d.exec():
            self.win.changed(self.table, d.result_id)

    def add_child(self):
        if self.table not in HIERARCHY[:-1]:
            return
        child = HIERARCHY[HIERARCHY.index(self.table) + 1]
        ct = BY_KEY[child]
        if self.table == "asset":           # con của cấu kiện: mặt hoặc cấu kiện con
            m = QMenu(self)
            a1 = m.addAction("Mặt cấu kiện")
            a2 = m.addAction("Cấu kiện con")
            act = m.exec(self.cursor().pos())
            if act is a2:
                rec = self.win.db.get("asset", self.rid)
                self.win.new_record("asset", {"SystemID": rec["SystemID"], "ParentID": self.rid})
                return
            if act is not a1:
                return
        self.win.new_record(child, {ct.hier: self.rid})

    def remove(self):
        if self.table:
            self.win.delete_record(self.table, self.rid)

    def export_dossier(self):
        if self.table != "asset":
            return
        p, _ = QFileDialog.getSaveFileName(self, "Xuất hồ sơ cấu kiện", str(self.win.db.path.parent / f"Ho_so_{self.rid}.html"),
                                           "HTML (*.html);;JSON (*.json)")
        if not p:
            return
        if p.lower().endswith(".json"):
            import json
            Path(p).write_text(json.dumps(exchange.dossier(self.win.db, self.rid), ensure_ascii=False, indent=1,
                                          default=str), encoding="utf-8")
        else:
            Path(p).write_text(exchange.dossier_html(self.win.db, self.rid), encoding="utf-8")
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        self.win.status(f"Đã xuất hồ sơ {self.rid} → {p}")


class SectionWidget(QWidget):
    """Một phần liên kết trong hồ sơ: bảng + nút Thêm mới / Liên kết có sẵn / Mở / Sửa / Gỡ."""

    def __init__(self, win, table, col, rid, rows):
        super().__init__()
        self.win, self.t, self.col, self.rid = win, BY_KEY[table], col, rid
        db = win.db
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        bar = QHBoxLayout()
        self.other = None
        if self.t.link:
            a, ca, b, cb = self.t.link
            self.other, self.other_col = (b, cb) if col == ca else (a, ca)
            for txt, fn in ((f"＋ {BY_KEY[self.other].label} mới", self.add_new_linked),
                            ("🔗 Liên kết bản ghi có sẵn", self.add_link)):
                bt = QPushButton(txt)
                bt.clicked.connect(fn)
                bar.addWidget(bt)
        else:
            bt = QPushButton(f"＋ Thêm {self.t.label.lower()}")
            bt.clicked.connect(self.add_direct)
            bar.addWidget(bt)
        for txt, fn in (("Mở hồ sơ", self.open), ("Sửa", self.edit), ("Gỡ liên kết" if self.t.link else "Xoá", self.remove)):
            bt = QPushButton(txt)
            bt.clicked.connect(fn)
            bar.addWidget(bt)
            if txt in ("Xoá", "Gỡ liên kết"):
                T.set_role(bt, "danger")
        bar.addStretch()
        v.addLayout(bar)
        self.view = QTableWidget()
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.doubleClicked.connect(self.open)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(26)
        self.view.setAlternatingRowColors(True)
        self.view.setShowGrid(False)
        self.view.horizontalHeader().setHighlightSections(False)
        v.addWidget(self.view)
        if self.t.link:
            ot = BY_KEY[self.other]
            extra = [f for f in self.t.fields if f.type != "fk" and f.name != self.t.pk] + \
                    [f for f in self.t.fields if f.type == "fk" and f.name not in (self.col, self.other_col)]
            ocols = [f for f in ot.fields if f.type not in ("longtext",) and f.name != ot.pk][:5]
            heads = [ot.f(ot.pk).label] + [f.label for f in ocols] + [f.label for f in extra]
            self.view.setColumnCount(len(heads))
            self.view.setHorizontalHeaderLabels(heads)
            self.view.setRowCount(len(rows))
            for i, r in enumerate(rows):
                o = db.get(self.other, r[self.other_col]) or {}
                vals = [r[self.other_col]] + [fmt(o.get(f.name)) for f in ocols] + [fmt(r.get(f.name)) for f in extra]
                for j, val in enumerate(vals):
                    it = QTableWidgetItem(fmt(val))
                    it.setData(Qt.UserRole, r[self.t.pk])
                    self.view.setItem(i, j, it)
        else:
            cols = [f for f in self.t.fields if f.type != "longtext" and f.name != col][:8]
            self.view.setColumnCount(len(cols))
            self.view.setHorizontalHeaderLabels([f.label for f in cols])
            self.view.setRowCount(len(rows))
            for i, r in enumerate(rows):
                for j, f in enumerate(cols):
                    v_ = r.get(f.name)
                    if f.type == "fk" and v_:
                        v_ = db.title(f.fk, v_) if f.name != self.t.pk else v_
                    it = QTableWidgetItem(fmt(v_))
                    it.setData(Qt.UserRole, r[self.t.pk])
                    if f.name == "Severity" and v_ and v_[0] in "34":
                        it.setForeground(QBrush(QColor("#c62828")))
                    self.view.setItem(i, j, it)
        self.view.resizeColumnsToContents()
        self.view.horizontalHeader().setStretchLastSection(True)

    def _sel(self):
        it = self.view.currentItem()
        return it.data(Qt.UserRole) if it else None

    def add_direct(self):
        self.win.new_record(self.t.key, {self.col: self.rid}, locked=(self.col,))

    def add_link(self):
        d = RecordDialog(self.win.db, self.t.key, prefill={self.col: self.rid}, locked=(self.col,), parent=self)
        if d.exec():
            self.win.changed(self.t.key, d.result_id)

    def add_new_linked(self):
        d = RecordDialog(self.win.db, self.other, parent=self)
        if not d.exec():
            return
        d2 = RecordDialog(self.win.db, self.t.key, prefill={self.col: self.rid, self.other_col: d.result_id},
                          locked=(self.col, self.other_col), parent=self)
        d2.setWindowTitle(f"Thông tin liên kết — {self.t.label}")
        d2.exec()
        self.win.changed(self.other, d.result_id)

    def open(self, *_):
        lid = self._sel()
        if not lid:
            return
        if self.t.link:
            r = self.win.db.get(self.t.key, lid)
            self.win.open_record(self.other, r[self.other_col])
        else:
            self.win.open_record(self.t.key, lid)

    def edit(self):
        lid = self._sel()
        if not lid:
            return
        d = RecordDialog(self.win.db, self.t.key, lid, parent=self)
        if d.exec():
            self.win.changed(self.t.key, d.result_id)

    def remove(self):
        lid = self._sel()
        if lid:
            self.win.delete_record(self.t.key, lid)


# ═══════════════════════════════════════════════════════════════════════════════════════════
class RegisterView(QWidget):
    """Sổ đăng ký: bảng đầy đủ của một loại metadata, lọc, thêm/sửa/xoá, CSV."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 8)
        bar = QHBoxLayout()
        self.combo = QComboBox()
        for g in GROUPS:
            for t in TABLES:
                if t.group == g:
                    self.combo.addItem(f"{g} › {t.label}", t.key)
        self.combo.currentIndexChanged.connect(lambda *_: self.reload())
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Lọc nhanh trong sổ…")
        self.filter.setClearButtonEnabled(True)
        bar.addWidget(QLabel("Sổ:"))
        bar.addWidget(self.combo, 2)
        bar.addWidget(self.filter, 2)
        for txt, fn in (("＋ Thêm", self.add), ("Sửa", self.edit), ("Xoá", self.remove), ("Mở hồ sơ", self.open),
                        ("Xuất CSV", self.export_csv), ("Nhập CSV", self.import_csv)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            bar.addWidget(b)
            if txt == "＋ Thêm":
                T.set_role(b, "primary")
            if txt == "Xoá":
                T.set_role(b, "danger")
        v.addLayout(bar)
        self.model = QStandardItemModel()
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.doubleClicked.connect(self.open)
        self.view.verticalHeader().setDefaultSectionSize(26)
        self.view.verticalHeader().setVisible(False)
        self.view.setAlternatingRowColors(True)
        self.view.setShowGrid(False)
        self.view.horizontalHeader().setHighlightSections(False)
        v.addWidget(self.view)
        self.count = QLabel()
        self.count.setObjectName("muted")
        v.addWidget(self.count)

    @property
    def table(self):
        return self.combo.currentData()

    def select_table(self, key):
        i = self.combo.findData(key)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        self.reload()

    def reload(self):
        if not self.win.db:
            return
        t = BY_KEY[self.table]
        rows = self.win.db.rows(t.key)
        cols = t.fields
        self.model.clear()
        self.model.setHorizontalHeaderLabels([f.label for f in cols] + [GOV_LABELS["ModifiedAt"]])
        for r in rows:
            line = []
            for f in cols:
                it = item(fmt(r.get(f.name)), r[t.pk])
                if f.type == "fk" and r.get(f.name):
                    it.setToolTip(self.win.db.title(f.fk, r[f.name]))
                if f.name == t.pk:
                    it.setFont(QFont("Consolas", 9))
                line.append(it)
            line.append(item(r.get("ModifiedAt"), r[t.pk], "#888"))
            self.model.appendRow(line)
        self.view.resizeColumnsToContents()
        for c in range(self.model.columnCount()):
            if self.view.columnWidth(c) > 320:
                self.view.setColumnWidth(c, 320)
        self.count.setText(f"{len(rows)} bản ghi · {t.label} · {t.group}")

    def _sel(self):
        ix = self.view.currentIndex()
        return self.proxy.data(ix, Qt.UserRole) if ix.isValid() else None

    def add(self):
        self.win.new_record(self.table, {})

    def edit(self):
        rid = self._sel()
        if rid:
            d = RecordDialog(self.win.db, self.table, rid, parent=self)
            if d.exec():
                self.win.changed(self.table, d.result_id)

    def remove(self):
        rid = self._sel()
        if rid:
            self.win.delete_record(self.table, rid)

    def open(self, *_):
        rid = self._sel()
        if rid:
            t = BY_KEY[self.table]
            if t.link:
                r = self.win.db.get(t.key, rid)
                self.win.open_record(t.link[2], r[t.link[3]])
            else:
                self.win.open_record(self.table, rid)

    def export_csv(self):
        t = BY_KEY[self.table]
        p, _ = QFileDialog.getSaveFileName(self, "Xuất CSV", str(self.win.db.path.parent / f"{t.key}.csv"), "CSV (*.csv)")
        if p:
            n = exchange.export_csv(self.win.db, t.key, p)
            self.win.status(f"Đã xuất {n} bản ghi {t.label} → {p}")

    def import_csv(self):
        t = BY_KEY[self.table]
        p, _ = QFileDialog.getOpenFileName(self, f"Nhập CSV vào sổ {t.label}", str(self.win.db.path.parent), "CSV (*.csv)")
        if not p:
            return
        try:
            st = exchange.import_csv(self.win.db, t.key, p)
        except Exception as e:
            QMessageBox.warning(self, "Nhập CSV", f"Không nhập được (đã huỷ toàn bộ):\n{e}")
            return
        self.win.changed(t.key, None)
        QMessageBox.information(self, "Nhập CSV", f"Thêm mới {st['insert']}, cập nhật {st['update']} bản ghi.")


# ═══════════════════════════════════════════════════════════════════════════════════════════
class Node(QGraphicsRectItem):
    def __init__(self, win, table, rid, text, color, center=False):
        super().__init__()
        self.win, self.table, self.rid = win, table, rid
        lab = QGraphicsSimpleTextItem(text, self)
        f = QFont("Segoe UI", 10 if center else 8)
        f.setBold(center)
        lab.setFont(f)
        lab.setBrush(QBrush(QColor("white")))
        br = lab.boundingRect()
        w, h = br.width() + 16, br.height() + 10
        self.setRect(-w / 2, -h / 2, w, h)
        lab.setPos(-br.width() / 2, -br.height() / 2)
        self.setBrush(QBrush(QColor(color)))
        self.setPen(QPen(QColor("#222" if center else color).darker(130), 2 if center else 1))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{BY_KEY[table].label}\n{text}\n(bấm để mở hồ sơ)")
        self.setZValue(2)

    def mousePressEvent(self, ev):
        self.win.open_record(self.table, self.rid, graph=True)


class GraphView(QGraphicsView):
    """Sơ đồ liên kết quanh một bản ghi: cha (phân cấp) ở trên, các nhóm liên kết xếp vòng quanh."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(QBrush(QColor("#faf7f0")))

    def wheelEvent(self, ev):
        s = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
        self.scale(s, s)

    def show_record(self, table, rid):
        db = self.win.db
        sc = self.scene()
        sc.clear()
        rec = db.get(table, rid) if db else None
        if not rec:
            return
        c = Node(self.win, table, rid, db.title(table, rec), TABLE_COLOR[table], center=True)
        sc.addItem(c)
        # nhóm liên kết
        groups: dict[str, list[tuple[str, str, str]]] = {}
        for t, col, rs in db.referencing(table, rid):
            for r in rs:
                if t.link:
                    a, ca, b, cb = t.link
                    other, ocol = (b, cb) if col == ca else (a, ca)
                    role = next((fmt(r.get(f.name)) for f in t.fields if f.type == "choice" and r.get(f.name)), "")
                    groups.setdefault(other, []).append((r[ocol], role, ""))
                else:
                    lbl = "" if not (t.key == "component_relation") else ("→ " if col == "SourceAssetID" else "← ")
                    if t.key == "component_relation":
                        other_id = r["TargetAssetID"] if col == "SourceAssetID" else r["SourceAssetID"]
                        groups.setdefault("component_relation", []).append(
                            (other_id, lbl + r["RelationType"], "asset"))
                    else:
                        groups.setdefault(t.key, []).append((r[t.pk], "", ""))
        # khoá ngoại đi ra (bản ghi này trỏ tới)
        t0 = BY_KEY[table]
        for f in t0.fields:
            if f.type == "fk" and rec.get(f.name) and f.name != t0.hier:
                groups.setdefault(f"→{f.fk}", []).append((rec[f.name], f.label, f.fk))
        # cha phân cấp: chuỗi ở phía trên
        chain = db.ancestors(table, rid)[:-1] if (t0.hier or table == "asset") else []
        y = -110 * len(chain)
        prev = None
        for ct, r in chain:
            n = Node(self.win, ct, r[BY_KEY[ct].pk], db.title(ct, r), TABLE_COLOR[ct])
            n.setPos(0, y)
            sc.addItem(n)
            if prev is not None:
                self._edge(prev.pos(), n.pos(), "#999")
            prev, y = n, y + 110
        if prev is not None:
            self._edge(prev.pos(), c.pos(), "#999", "thuộc về")
        keys = list(groups)
        if not keys:
            return
        # hai cột: nhóm liên kết chia đều trái / phải, mỗi nhóm là một khối xếp dọc
        ROW, GAP, MAXN = 28, 34, 12
        size = lambda k: 26 + min(len(groups[k]), MAXN) * ROW + (18 if len(groups[k]) > MAXN else 0)
        sides = ([], [])
        hs = [0, 0]
        for k in sorted(keys, key=size, reverse=True):
            s = 0 if hs[0] <= hs[1] else 1
            sides[s].append(k)
            hs[s] += size(k) + GAP
        cw = c.rect().width() / 2
        for s, ks in enumerate(sides):
            x_edge = -(cw + 260) if s == 0 else (cw + 260)
            y = -hs[s] / 2
            for k in ks:
                items = groups[k]
                if k.startswith("→"):
                    tab, label = k[1:], "Tham chiếu tới"
                elif k == "component_relation":
                    tab, label = "asset", BY_KEY["component_relation"].label
                else:
                    tab, label = k, BY_KEY[k].label
                head = QGraphicsSimpleTextItem(f"{label} ({len(items)})")
                hf = QFont("Segoe UI", 9)
                hf.setBold(True)
                head.setFont(hf)
                head.setBrush(QBrush(QColor(TABLE_COLOR[tab])))
                hw = head.boundingRect().width()
                head.setPos(x_edge - hw if s == 0 else x_edge, y)
                sc.addItem(head)
                y += 26
                for oid, role, ttab in items[:MAXN]:
                    ot = ttab or tab
                    orec = db.get(ot, oid)
                    txt = db.title(ot, orec) if orec else str(oid)
                    if len(txt) > 48:
                        txt = txt[:46] + "…"
                    n = Node(self.win, ot, oid, txt, TABLE_COLOR[ot])
                    w = n.rect().width()
                    n.setPos(x_edge - w / 2 if s == 0 else x_edge + w / 2, y + ROW / 2 - 4)
                    sc.addItem(n)
                    anchor = n.pos() + (QPointF(w / 2, 0) if s == 0 else QPointF(-w / 2, 0))
                    self._edge(c.pos() + QPointF(-cw if s == 0 else cw, 0), anchor, TABLE_COLOR[ot], role)
                    y += ROW
                if len(items) > MAXN:
                    more = QGraphicsSimpleTextItem(f"… và {len(items) - MAXN} bản ghi khác (xem tab Hồ sơ)")
                    more.setBrush(QBrush(QColor("#777")))
                    more.setPos(x_edge - more.boundingRect().width() if s == 0 else x_edge, y)
                    sc.addItem(more)
                    y += 18
                y += GAP
        self.setSceneRect(sc.itemsBoundingRect().adjusted(-60, -60, 60, 60))
        self.resetTransform()
        self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)

    def _edge(self, p1, p2, color, label=""):
        ln = QGraphicsLineItem(p1.x(), p1.y(), p2.x(), p2.y())
        pen = QPen(QColor(color))
        pen.setWidthF(1.2)
        ln.setPen(pen)
        ln.setOpacity(0.55)
        ln.setZValue(0)
        self.scene().addItem(ln)
        if label:
            t = QGraphicsSimpleTextItem(label)
            t.setFont(QFont("Segoe UI", 7))
            t.setBrush(QBrush(QColor("#555")))
            t.setPos((p1.x() * 0.4 + p2.x() * 0.6), (p1.y() * 0.4 + p2.y() * 0.6) - 12)
            t.setZValue(1)
            self.scene().addItem(t)


# ═══════════════════════════════════════════════════════════════════════════════════════════
class MainWindow(QMainWindow):
    def __init__(self, path: str | Path | None = None):
        super().__init__()
        self.settings = QSettings("HBIM", "HBIM-Metadata")
        self.db: MetaDB | None = None
        self.hist: list[tuple[str, str]] = []
        self.resize(1500, 920)
        self._ui()
        p = path or self.settings.value("last_db", "")
        if p and Path(p).exists():
            self.open_db(p)
        else:
            self.status("Chưa mở CSDL — chọn “Mới”, “Mở” hoặc “Dữ liệu mẫu”.")
            self.setWindowTitle(APP)

    # ── giao diện ─────────────────────────────────────────────────────────────────────────
    def _ui(self):
        tb = QToolBar("Chính")
        tb.setObjectName("mainBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setContextMenuPolicy(Qt.PreventContextMenu)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        brand = QLabel("◆ HBIM Metadata")
        brand.setObjectName("brand")
        tb.addWidget(brand)
        sub = QLabel(f"v{VERSION}")
        sub.setObjectName("brandSub")
        tb.addWidget(sub)
        tb.addSeparator()

        def act(text, fn, menu=None, key=None, tip=None):
            a = QAction(text, self)
            a.triggered.connect(fn)
            if key:
                a.setShortcut(QKeySequence(key))
            if tip:
                a.setToolTip(tip)
            (menu or tb).addAction(a)
            return a
        act("Mới", self.new_db, key="Ctrl+N", tip="Tạo CSDL metadata mới (.hbmeta)")
        act("Mở", self.pick_db, key="Ctrl+O")
        act("Dữ liệu mẫu", self.sample_db, tip="Tạo CSDL minh hoạ 'Đình làng Mẫu' đủ 13 nhóm metadata")
        tb.addSeparator()
        add = QToolButton()
        add.setText("＋ Thêm bản ghi")
        add.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(add)
        for g in GROUPS:
            sm = m.addMenu(g)
            for t in TABLES:
                if t.group == g:
                    act(t.label, (lambda checked=False, k=t.key: self.new_record(k, self._prefill(k))), sm)
        add.setMenu(m)
        tb.addWidget(add)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Tìm mã, tên, hư hỏng, vật liệu… (không cần dấu)   Ctrl+F")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(320)
        fa = QAction("Tìm", self)
        fa.setShortcut(QKeySequence("Ctrl+F"))
        fa.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(fa)
        self.search.returnPressed.connect(self.do_search)
        tb.addWidget(self.search)
        tb.addSeparator()
        imp = act("📐 Nhập bản vẽ → HBIM", self.import_drawing, key="Ctrl+I",
                  tip="Đọc bản vẽ PDF / DXF / DWG / ảnh, nhận lưới cột và cao độ, tự tạo HBIM cơ bản")
        tb.widgetForAction(imp).setObjectName("primary")
        act("Kiểm tra QA/QC", self.run_qa, key="F7")
        ex = QToolButton()
        ex.setText("Xuất / nhập")
        ex.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(ex)
        act("Xuất toàn bộ CSDL (JSON lưu trữ)…", self.export_json, m)
        act("Xuất tất cả sổ đăng ký (CSV cho Excel)…", self.export_csv_all, m)
        act("Xuất tham số cho Revit (CSV/JSON theo AssetID = Mark)…", self.export_revit, m)
        m.addSeparator()
        act("Nhập CSDL từ JSON (gộp)…", self.import_json, m)
        act("Nhập danh sách phần tử từ Revit (ElementId, Mark, IfcGuid)…", self.import_revit, m)
        m.addSeparator()
        act("Tính lại checksum mọi tệp số", self.rehash, m)
        act("Đăng ký tệp số từ máy…", self.register_files, m)
        act("Sao lưu CSDL…", self.backup, m)
        ex.setMenu(m)
        tb.addWidget(ex)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)
        ul = QLabel("Người dùng")
        ul.setObjectName("userLabel")
        tb.addWidget(ul)
        self.user = QLineEdit(self.settings.value("user", os.environ.get("USERNAME", "")))
        self.user.setMaximumWidth(140)
        self.user.setToolTip("Tên ghi vào cột Người tạo / Người sửa và nhật ký thay đổi")
        self.user.editingFinished.connect(self._set_user)
        tb.addWidget(self.user)

        sp = QSplitter()
        sp.setContentsMargins(8, 8, 8, 4)
        sp.setChildrenCollapsible(False)
        left = QTabWidget()
        left.setObjectName("sideTabs")
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.itemClicked.connect(self._tree_click)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        left.addTab(self.tree, "Phân cấp không gian")
        self.groups = QTreeWidget()
        self.groups.setHeaderLabels(["Nhóm metadata", "Số bản ghi"])
        self.groups.setIndentation(14)
        self.groups.header().setHighlightSections(False)
        self.groups.itemClicked.connect(self._group_click)
        left.addTab(self.groups, "13 nhóm metadata")
        sp.addWidget(left)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.dash = QTextBrowser()
        self.dash.document().setDefaultStyleSheet(T.DOC_CSS)
        self.dash.document().setDocumentMargin(22)
        self.dash.setOpenLinks(False)
        self.dash.anchorClicked.connect(lambda u: self._dash_link(u.toString()))
        self.record = RecordView(self)
        self.graph = GraphView(self)
        self.viewer3d = Viewer3D(self)
        self.register = RegisterView(self)
        self.qa_view = QTableWidget()
        self.qa_view.setColumnCount(4)
        self.qa_view.setHorizontalHeaderLabels(["Mức", "Sổ", "Mã", "Nội dung"])
        self.qa_view.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.qa_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.qa_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.qa_view.doubleClicked.connect(self._qa_open)
        self.log_view = QTableWidget()
        self.log_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.log_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.log_view.doubleClicked.connect(self._log_open)
        for tv in (self.qa_view, self.log_view):
            tv.verticalHeader().setVisible(False)
            tv.verticalHeader().setDefaultSectionSize(26)
            tv.setAlternatingRowColors(True)
            tv.setShowGrid(False)
            tv.horizontalHeader().setHighlightSections(False)
        for w, name in ((self.dash, "Tổng quan"), (self.record, "Hồ sơ"), (self.graph, "Sơ đồ liên kết"), (self.viewer3d, "Mô hình 3D"),
                        (self.register, "Sổ đăng ký"), (self.qa_view, "Kiểm tra QA/QC"),
                        (self.log_view, "Nhật ký thay đổi")):
            self.tabs.addTab(w, name)
        self.tabs.currentChanged.connect(self._tab_changed)
        sp.addWidget(self.tabs)
        left.setMinimumWidth(300)
        sp.setStretchFactor(1, 1)
        sp.setSizes([380, 1120])
        self.setCentralWidget(sp)
        self.db_label = QLabel()
        self.statusBar().addPermanentWidget(self.db_label)
        self.statusBar().setSizeGripEnabled(False)

    def status(self, msg):
        self.statusBar().showMessage(msg, 15000)

    def _set_user(self):
        self.settings.setValue("user", self.user.text())
        if self.db:
            self.db.user = self.user.text() or "không rõ"

    def _prefill(self, key):
        """Điền sẵn khoá cha theo bản ghi đang mở (vd. đang xem cấu kiện → thêm hư hỏng cho cấu kiện đó)."""
        if not self.record.table:
            return {}
        t = BY_KEY[key]
        for f in t.fields:
            if f.type == "fk" and f.fk == self.record.table and f.required:
                return {f.name: self.record.rid}
        return {}

    # ── CSDL ──────────────────────────────────────────────────────────────────────────────
    def open_db(self, path):
        if self.db:
            self.db.close()
        self.db = MetaDB(path, self.user.text())
        self.settings.setValue("last_db", str(path))
        self.setWindowTitle(f"{Path(path).name} — {APP} {VERSION}")
        self.db_label.setText(f"CSDL: {Path(path).name}")
        self.hist.clear()
        self.record.table = self.record.rid = None
        self.refresh_all()
        self.tabs.setCurrentWidget(self.dash)
        self.status(f"Đã mở {path}")

    def new_db(self):
        DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
        p, _ = QFileDialog.getSaveFileName(self, "Tạo CSDL metadata mới", str(DEFAULT_DIR / "HBIM_Metadata.hbmeta"),
                                           "HBIM Metadata (*.hbmeta)")
        if p:
            if Path(p).exists():
                QMessageBox.warning(self, APP, "Tệp đã tồn tại — dùng “Mở” để mở tệp này.")
                return
            self.open_db(p)

    def pick_db(self):
        p, _ = QFileDialog.getOpenFileName(self, "Mở CSDL metadata", str(DEFAULT_DIR), "HBIM Metadata (*.hbmeta);;Tất cả (*)")
        if p:
            self.open_db(p)

    def sample_db(self):
        DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
        p = DEFAULT_DIR / "Dinh_lang_Mau.hbmeta"
        if p.exists():
            r = QMessageBox.question(self, APP, f"{p.name} đã có. Mở tệp đó (Yes) hay tạo lại từ đầu (No)?",
                                     QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return
            if r == QMessageBox.Yes:
                self.open_db(p)
                return
            if self.db and self.db.path.resolve() == p.resolve():
                self.db.close()
                self.db = None
            for suf in ("", "-wal", "-shm"):
                Path(str(p) + suf).unlink(missing_ok=True)
        db = MetaDB(p, self.user.text() or "mẫu")
        build_sample(db)
        db.close()
        self.open_db(p)
        aid = "DLM01-DD-GG-KG-CC-002"
        if self.db.get("asset", aid):
            self.open_record("asset", aid)

    def backup(self):
        import datetime as dt
        import sqlite3
        p, _ = QFileDialog.getSaveFileName(self, "Sao lưu", str(self.db.path.with_name(
            f"{self.db.path.stem}_backup_{dt.datetime.now():%Y%m%d_%H%M}.hbmeta")), "HBIM Metadata (*.hbmeta)")
        if p:
            dst = sqlite3.connect(p)
            self.db.con.backup(dst)
            dst.close()
            self.status(f"Đã sao lưu → {p}")

    # ── làm mới ───────────────────────────────────────────────────────────────────────────
    def refresh_all(self):
        self.refresh_tree()
        self.refresh_groups()
        self.refresh_dash()
        self.register.reload()
        self.refresh_log()

    def changed(self, table, rid):
        """Sau mỗi thay đổi: làm mới các khung nhìn, mở lại bản ghi đang xem (mã có thể đã đổi)."""
        cur = (self.record.table, self.record.rid)
        if cur[0] == table and rid and cur[1] and not self.db.get(table, cur[1]):
            cur = (table, rid)
        self.refresh_all()
        if cur[0] and self.db.get(*cur):
            self.record.show_record(*cur)
            if self.tabs.currentWidget() is self.graph:
                self.graph.show_record(*cur)
        elif table and rid and not BY_KEY[table].link:
            self.open_record(table, rid)
        self._select_in_tree(*(cur if cur[0] else (table, rid)))

    def refresh_tree(self):
        self.tree.clear()
        if not self.db:
            return
        db = self.db

        def add(parent, table, rec):
            t = BY_KEY[table]
            label = rec.get(t.title) or rec[t.pk]
            it = QTreeWidgetItem([f"{ICON.get(table, '')} {label}   ·  {rec[t.pk]}"])
            it.setData(0, Qt.UserRole, (table, rec[t.pk]))
            it.setForeground(0, QBrush(QColor(TABLE_COLOR[table])))
            if table == "asset":
                n = db.con.execute('SELECT COUNT(*) FROM damage WHERE "AssetID"=? AND substr("Severity",1,1) IN (\'3\',\'4\')',
                                   (rec["AssetID"],)).fetchone()[0]
                if n:
                    it.setText(0, it.text(0) + f"   ⚠{n}")
                    it.setToolTip(0, f"{n} hư hỏng mức nặng / nguy hiểm")
            (parent.addChild(it) if isinstance(parent, QTreeWidgetItem) else self.tree.addTopLevelItem(it))
            if table == "asset":
                for f in db.rows("component_face", '"AssetID"=?', (rec["AssetID"],)):
                    add(it, "component_face", f)
                for c in db.sub_assets(rec["AssetID"]):
                    add(it, "asset", c)
            elif table in HIERARCHY[:-1]:
                child = HIERARCHY[HIERARCHY.index(table) + 1]
                for c in db.children(table, rec[t.pk]):
                    add(it, child, c)
            return it
        for p in db.rows("project"):
            add(None, "project", p)
        self.tree.expandToDepth(3)

    def refresh_groups(self):
        self.groups.clear()
        if not self.db:
            return
        st = self.db.stats()
        for gi, g in enumerate(GROUPS):
            ts = [t for t in TABLES if t.group == g]
            gi_ = QTreeWidgetItem([g, str(sum(st[t.key] for t in ts))])
            gi_.setForeground(0, QBrush(QColor(GROUP_COLORS[gi])))
            f = gi_.font(0)
            f.setBold(True)
            gi_.setFont(0, f)
            for t in ts:
                c = QTreeWidgetItem([("   ↔ " if t.link else "") + t.label, str(st[t.key])])
                c.setData(0, Qt.UserRole, t.key)
                c.setToolTip(0, f"Bảng {t.key} · khoá chính {t.pk}" + (" · bảng liên kết N:M" if t.link else ""))
                gi_.addChild(c)
            gi_.setData(0, Qt.UserRole, ts[0].key)
            self.groups.addTopLevelItem(gi_)
        self.groups.expandAll()
        self.groups.resizeColumnToContents(0)

    def refresh_dash(self):
        e = html.escape
        if not self.db:
            self.dash.setHtml(
                f"<div style='margin-top:60px' align=center><p style='font-size:30pt;color:{T.ACCENT}'>◆</p>"
                f"<h1>{APP}</h1><p class='muted'>Quản lý metadata HBIM di sản theo 13 nhóm</p><br>"
                f"<p>Bấm <b>Mới</b> để tạo CSDL, <b>Mở</b> để mở tệp .hbmeta, hoặc "
                f"<b>Dữ liệu mẫu</b> để xem thử.</p></div>")
            return
        db = self.db
        st = db.stats()
        assets = db.rows("asset")
        damages = db.rows("damage")
        sc = [qa.asset_completeness(db, a)[0] for a in assets]
        avg = sum(sc) / len(sc) if sc else 0

        def card(label, value, note="", color=T.TEXT):
            return (f"<td width='20%' bgcolor='{T.SURFACE_ALT}' style='border:1px solid {T.BORDER};padding:12px 14px'>"
                    f"<span style='color:{T.MUTED}'>{label}</span><br>"
                    f"<span style='font-size:20pt;font-weight:600;color:{color}'>{value}</span><br>"
                    f"<span style='color:{T.FAINT}'>{note}&nbsp;</span></td>")

        h = [f"<p style='margin:0'>{T.pill('CSDL METADATA', T.ACCENT)}</p>",
             f"<h1 style='margin-top:4px'>{e(db.path.stem)}</h1>",
             f"<p class='muted' style='margin-top:2px'>{e(str(db.path))} · lược đồ v{db.info('schema_version')}"
             f" · tạo {e(str(db.info('created_at') or '')[:16].replace('T', ' '))}</p>"]
        sev_hi = sum(1 for d in damages if str(d.get("Severity") or "")[:1] in "34")
        h.append("<table width='100%' cellspacing=10 cellpadding=0 style='margin:4px -10px 0 -10px'><tr>"
                 + card("Cấu kiện", f"{len(assets):,}".replace(",", "."), f"{st['system']} hệ kết cấu · {st['zone']} gian")
                 + card("Độ đầy đủ TB", f"{avg:.0f}%", f"{sum(1 for s in sc if s >= 85)} đạt ≥85%", T.score_color(avg))
                 + card("Hư hỏng", len(damages), f"{sev_hi} mức 3–4" if damages else "chưa ghi nhận",
                        T.BAD if sev_hi else T.TEXT)
                 + card("Chứng cứ / tư liệu", st["evidence"], f"{st.get('asset_evidence', 0)} liên kết")
                 + card("Quan hệ cấu kiện", f"{st.get('component_relation', 0):,}".replace(",", "."), "mộng, đỡ, liên kết")
                 + "</tr></table>")

        # cột trái: sổ đăng ký theo nhóm · cột phải: cấu kiện theo loại
        reg = [f"<h3>Sổ đăng ký theo 13 nhóm</h3><table width='100%' cellspacing=0 cellpadding=5 "
               f"style='border-collapse:collapse'>"]
        for gi, g in enumerate(GROUPS):
            ts = [t for t in TABLES if t.group == g]
            for j, t in enumerate(ts):
                n = st[t.key]
                bd = f"border-top:1px solid {T.BORDER};" if j == 0 else ""
                reg.append(
                    f"<tr><td width='42%' style='{bd}color:{GROUP_COLORS[gi]};font-weight:600'>{e(g) if j == 0 else ''}</td>"
                    f"<td style='{bd}'><a href='reg:{t.key}'>{'↔ ' if t.link else ''}{e(t.label)}</a></td>"
                    f"<td align=right style='{bd}color:{T.TEXT if n else T.FAINT}'>{n}</td></tr>")
        reg.append("</table>")

        side = []
        if assets:
            byt = Counter(a["ComponentType"] for a in assets)
            mx = max(byt.values())
            side.append("<h3>Cấu kiện theo loại</h3><table width='100%' cellspacing=0 cellpadding=3>")
            for k, v in byt.most_common(16):
                w = max(1, round(100 * v / mx))
                side.append(
                    f"<tr><td width='34%' style='color:{T.MUTED}'>{e(str(k))}</td>"
                    f"<td><table width='100%' cellspacing=0 cellpadding=0><tr>"
                    f"<td width='{w}%' bgcolor='{T.soft(T.ACCENT, 0.55)}' style='font-size:6pt'>&nbsp;</td>"
                    + (f"<td width='{100 - w}%'></td>" if w < 100 else "") + "</tr></table></td>"
                    f"<td width='12%' align=right>{v}</td></tr>")
            if len(byt) > 16:
                rest = sum(v for _, v in byt.most_common()[16:])
                side.append(f"<tr><td colspan=3 class='faint'>+ {len(byt) - 16} loại khác ({rest} cấu kiện)</td></tr>")
            side.append("</table>")
            bys = Counter(a["ModelStatus"] for a in assets)
            side.append("<h3>Trạng thái mô hình</h3><p>" + " &nbsp;".join(
                T.pill(f"{e(str(k))} · {v}", T.INFO) for k, v in bys.most_common()) + "</p>")
            if damages:
                sev = Counter(d["Severity"] for d in damages)
                side.append("<h3>Hư hỏng theo mức độ</h3><p>" + " &nbsp;".join(
                    T.pill(f"{e(str(k))}: {v}", T.BAD if str(k)[:1] in "34" else T.WARN) for k, v in sorted(sev.items()))
                    + "</p>")
            worst = sorted(zip(sc, assets), key=lambda x: x[0])[:5]
            side.append("<h3>Thiếu thông tin nhiều nhất</h3><table width='100%' cellspacing=0 cellpadding=3>")
            for s, a in worst:
                side.append(f"<tr><td><a href='rec:asset:{e(a['AssetID'])}'>{e(a['AssetID'])}</a></td>"
                            f"<td align=right style='color:{T.score_color(s)};font-weight:600'>{s:.0f}%</td></tr>")
            side.append("</table>")
        side.append("<h3>Ba khoá liên kết cốt lõi</h3>"
                    f"<p><b>AssetID</b> <span class='muted'>— định danh cấu kiện, cầu nối với Mark trong Revit</span><br>"
                    f"<b>EvidenceID / FileID</b> <span class='muted'>— truy xuất chứng cứ, dữ liệu gốc, tệp số</span><br>"
                    f"<b>InterventionID / ModelVersionID</b> <span class='muted'>— lịch sử can thiệp và phiên bản</span></p>")

        h.append("<table width='100%' cellspacing=0 cellpadding=0><tr>"
                 f"<td width='48%'>{''.join(reg)}</td><td width='4%'></td>"
                 f"<td width='48%'>{''.join(side)}</td></tr></table>")
        self.dash.setHtml("".join(h))

    def _dash_link(self, s):
        if s.startswith("reg:"):
            self.register.select_table(s[4:])
            self.tabs.setCurrentWidget(self.register)
        elif s.startswith("rec:"):
            _, t, rid = s.split(":", 2)
            self.open_record(t, rid)

    def refresh_log(self):
        if not self.db:
            return
        logs = self.db.history(limit=2000)
        v = self.log_view
        v.clear()
        v.setColumnCount(6)
        v.setHorizontalHeaderLabels(["Thời điểm", "Người", "Sổ", "Mã", "Hành động", "Nội dung"])
        v.setRowCount(len(logs))
        for i, lg in enumerate(logs):
            t = BY_KEY.get(lg["TableName"])
            for j, val in enumerate((lg["At"], lg["User"], t.label if t else lg["TableName"], lg["RecordID"],
                                     lg["Action"], (lg["After"] or lg["Before"] or "")[:400])):
                it = QTableWidgetItem(val or "")
                it.setData(Qt.UserRole, (lg["TableName"], lg["RecordID"]))
                v.setItem(i, j, it)
        v.resizeColumnsToContents()
        v.setColumnWidth(5, 600)

    # ── điều hướng ────────────────────────────────────────────────────────────────────────
    def open_record(self, table, rid, graph=False):
        if not self.db or not self.db.get(table, rid):
            return
        if not self.hist or self.hist[-1] != (table, rid):
            self.hist.append((table, rid))
        self.record.show_record(table, rid)
        if not graph and self.tabs.currentWidget() is self.viewer3d:
            if table == "asset":
                self.viewer3d.highlight(rid)
            elif table == "building" and rid in getattr(self.viewer3d, "files", {}):
                self.viewer3d.show_building(rid)
            self._select_in_tree(table, rid)
            return
        if graph or self.tabs.currentWidget() is self.graph:
            self.graph.show_record(table, rid)
            self.tabs.setCurrentWidget(self.graph)
        else:
            self.tabs.setCurrentWidget(self.record)
        self._select_in_tree(table, rid)

    def go_back(self):
        if len(self.hist) > 1:
            self.hist.pop()
            t, rid = self.hist[-1]
            if self.db.get(t, rid):
                self.record.show_record(t, rid)
                self._select_in_tree(t, rid)

    def show_graph(self):
        if self.record.table:
            self.graph.show_record(self.record.table, self.record.rid)
        self.tabs.setCurrentWidget(self.graph)

    def _tab_changed(self, i):
        if self.tabs.widget(i) is self.graph and self.record.table:
            self.graph.show_record(self.record.table, self.record.rid)
        if self.tabs.widget(i) is self.viewer3d and self.db:
            self.viewer3d.refresh_list()
            b = self._building_of_current()
            if b and b in self.viewer3d.files:
                self.viewer3d.show_building(b)
            elif self.viewer3d.plotter is None and self.viewer3d.files:
                self.viewer3d.reload()
            if self.record.table == "asset":
                self.viewer3d.highlight(self.record.rid)

    def _building_of_current(self):
        if not self.record.table or self.record.table not in HIERARCHY:
            return None
        for t, r in self.db.ancestors(self.record.table, self.record.rid):
            if t == "building":
                return r["BuildingID"]
        return None

    def import_drawing(self):
        if not self._need_db():
            return
        from .import_dialog import ImportDrawingDialog
        d = ImportDrawingDialog(self.db, self)
        if d.exec() and d.result:
            r = d.result
            self.changed(None, None)
            self.open_record("building", r["building"])
            self.tabs.setCurrentWidget(self.viewer3d)
            self.viewer3d.show_building(r["building"])
            self.status(f"Đã tạo HBIM {r['building']}: {r['assets']} cấu kiện — IFC: {r.get('ifc', '')}")

    def _select_in_tree(self, table, rid):
        if table not in HIERARCHY:
            return
        it = self._find_item(self.tree.invisibleRootItem(), (table, rid))
        if it:
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)

    def _find_item(self, root, key):
        for i in range(root.childCount()):
            c = root.child(i)
            if c.data(0, Qt.UserRole) == key:
                return c
            r = self._find_item(c, key)
            if r:
                return r
        return None

    def _tree_click(self, it, _col):
        d = it.data(0, Qt.UserRole)
        if d:
            self.open_record(*d)

    def _group_click(self, it, _col):
        k = it.data(0, Qt.UserRole)
        if k:
            self.register.select_table(k)
            self.tabs.setCurrentWidget(self.register)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        m = QMenu(self)
        if not it:
            m.addAction("Thêm dự án", lambda: self.new_record("project", {}))
        else:
            table, rid = it.data(0, Qt.UserRole)
            self.open_record(table, rid)
            if table in HIERARCHY[:-1]:
                child = HIERARCHY[HIERARCHY.index(table) + 1]
                if table == "asset":
                    rec = self.db.get("asset", rid)
                    m.addAction("Thêm cấu kiện con", lambda: self.new_record(
                        "asset", {"SystemID": rec["SystemID"], "ParentID": rid}))
                m.addAction(f"Thêm {BY_KEY[child].label.lower()}",
                            lambda: self.new_record(child, {BY_KEY[child].hier: rid}))
            if table == "asset":
                m.addAction("Thêm hư hỏng", lambda: self.new_record("damage", {"AssetID": rid}))
                m.addAction("Nhân bản cấu kiện", lambda: self.duplicate_asset(rid))
            m.addAction("Sửa", self.record.edit)
            m.addAction("Sơ đồ liên kết", self.show_graph)
            m.addSeparator()
            m.addAction("Xoá", lambda: self.delete_record(table, rid))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ── ghi ───────────────────────────────────────────────────────────────────────────────
    def new_record(self, table, prefill, locked=()):
        if not self.db:
            QMessageBox.information(self, APP, "Hãy mở hoặc tạo CSDL trước.")
            return
        d = RecordDialog(self.db, table, prefill=prefill, locked=locked, parent=self)
        if d.exec():
            self.changed(table, d.result_id)
            if not BY_KEY[table].link and table in HIERARCHY:
                self.open_record(table, d.result_id)

    def duplicate_asset(self, rid):
        rec = self.db.get("asset", rid)
        new = {k: v for k, v in rec.items() if k in BY_KEY["asset"].cols and k != "AssetID"}
        new["TraditionalName"] = (new.get("TraditionalName") or "") + " (bản sao)"
        nid = self.db.insert("asset", new)
        for m in self.db.rows("asset_material", '"AssetID"=?', (rid,)):
            self.db.link("asset_material", nid, m["MaterialID"], {"Portion": m.get("Portion")})
        self.changed("asset", nid)
        self.open_record("asset", nid)

    def delete_record(self, table, rid):
        t = BY_KEY[table]
        dep = self.db.dependents_count(table, rid)
        msg = f"Xoá {t.label} “{self.db.title(table, rid)}”?"
        if dep:
            msg += "\n\nSẽ xoá dây chuyền:\n" + "\n".join(f"  • {k}: {v}" for k, v in dep.items())
        extra, files = self.db.auto_model_records(table, rid)
        if extra:
            msg += (f"\n\nXoá kèm mô hình dựng tự động: {len(extra)} bản ghi (phiên bản mô hình, hình học, tệp số, "
                    f"chứng cứ bản vẽ chỉ dùng cho công trình này)")
            msg += f"; {len(files)} tệp mô hình được đưa vào Thùng rác." if files else "."
        msg += "\n\nThao tác được ghi vào nhật ký (kèm dữ liệu cũ) nhưng không hoàn tác tự động được."
        if QMessageBox.question(self, "Xác nhận xoá", msg) != QMessageBox.Yes:
            return
        self.db.delete(table, rid)
        if (self.record.table, self.record.rid) == (table, rid):
            self.record.table = self.record.rid = None
            self.record.info.clear()
            self.record.sections.clear()
            self.hist = [h for h in self.hist if self.db.get(*h)]
            if self.hist:
                self.record.show_record(*self.hist[-1])
        self.changed(None, None)

    # ── tìm kiếm, QA ──────────────────────────────────────────────────────────────────────
    def do_search(self):
        if not self.db:
            return
        res = self.db.search(self.search.text())
        d = QDialog(self)
        d.setWindowTitle(f"Kết quả tìm “{self.search.text()}” — {len(res)}")
        d.resize(900, 520)
        v = QVBoxLayout(d)
        tw = QTableWidget(len(res), 3)
        tw.setHorizontalHeaderLabels(["Sổ", "Bản ghi", "Khớp ở trường"])
        tw.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tw.setSelectionBehavior(QAbstractItemView.SelectRows)
        for i, (t, rid, title, fld) in enumerate(res):
            for j, val in enumerate((BY_KEY[t].label, title, fld)):
                it = QTableWidgetItem(val)
                it.setData(Qt.UserRole, (t, rid))
                tw.setItem(i, j, it)
        tw.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

        def go(ix):
            t, rid = tw.item(ix.row(), 0).data(Qt.UserRole)
            bt = BY_KEY[t]
            if bt.link:
                r = self.db.get(t, rid)
                t, rid = bt.link[2], r[bt.link[3]]
            d.accept()
            self.open_record(t, rid)
        tw.doubleClicked.connect(go)
        v.addWidget(QLabel("Bấm đúp để mở hồ sơ."))
        v.addWidget(tw)
        d.exec()

    def run_qa(self):
        if not self.db:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            iss = qa.run_checks(self.db)
        finally:
            QApplication.restoreOverrideCursor()
        v = self.qa_view
        v.setRowCount(len(iss))
        col = {qa.ERR: "#c62828", qa.WARN: "#b8860b", qa.INFO: "#1565c0"}
        for i, s in enumerate(iss):
            for j, val in enumerate((s.level, BY_KEY[s.table].label if s.table in BY_KEY else s.table, s.rid, s.message)):
                it = QTableWidgetItem(val)
                it.setData(Qt.UserRole, (s.table, s.rid))
                if j == 0:
                    it.setForeground(QBrush(QColor(col[s.level])))
                v.setItem(i, j, it)
        v.resizeColumnsToContents()
        v.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.tabs.setCurrentWidget(v)
        c = Counter(s.level for s in iss)
        self.status(f"QA/QC: {c[qa.ERR]} lỗi, {c[qa.WARN]} cảnh báo, {c[qa.INFO]} gợi ý — bấm đúp để mở bản ghi")

    def _qa_open(self, ix):
        t, rid = self.qa_view.item(ix.row(), 0).data(Qt.UserRole)
        if t in BY_KEY and self.db.get(t, rid):
            self.open_record(t, rid)

    def _log_open(self, ix):
        t, rid = self.log_view.item(ix.row(), 0).data(Qt.UserRole)
        if t in BY_KEY and self.db.get(t, rid):
            bt = BY_KEY[t]
            if bt.link:
                r = self.db.get(t, rid)
                t, rid = bt.link[2], r[bt.link[3]]
            self.open_record(t, rid)

    # ── xuất / nhập ───────────────────────────────────────────────────────────────────────
    def _need_db(self):
        if not self.db:
            QMessageBox.information(self, APP, "Hãy mở hoặc tạo CSDL trước.")
        return bool(self.db)

    def export_json(self):
        if not self._need_db():
            return
        p, _ = QFileDialog.getSaveFileName(self, "Xuất JSON", str(self.db.path.with_suffix(".json")), "JSON (*.json)")
        if p:
            n = exchange.export_json(self.db, p)
            self.status(f"Đã xuất {n} bản ghi + nhật ký → {p}")

    def export_csv_all(self):
        if not self._need_db():
            return
        d = QFileDialog.getExistingDirectory(self, "Thư mục xuất CSV", str(self.db.path.parent))
        if d:
            folder = Path(d) / f"{self.db.path.stem}_CSV"
            n = exchange.export_csv_all(self.db, folder)
            self.status(f"Đã xuất {n} bản ghi ({len(TABLES)} sổ) → {folder}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def export_revit(self):
        if not self._need_db():
            return
        p, _ = QFileDialog.getSaveFileName(self, "Xuất tham số cho Revit", str(self.db.path.with_name(
            self.db.path.stem + "_Revit_params.csv")), "CSV (*.csv);;JSON (*.json)")
        if p:
            n = exchange.export_revit(self.db, p)
            QMessageBox.information(self, "Xuất cho Revit",
                                    f"Đã xuất {n} cấu kiện → {p}\n\nTrong Revit: dán nội dung "
                                    f"{Path(__file__).parent / 'revit' / 'HBIM_Meta_Sync.py'} vào nút Python Script "
                                    "của Dynamo để ghi tham số vào phần tử có Mark = AssetID.")

    def import_json(self):
        if not self._need_db():
            return
        p, _ = QFileDialog.getOpenFileName(self, "Nhập JSON", str(self.db.path.parent), "JSON (*.json)")
        if not p:
            return
        try:
            st = exchange.import_json(self.db, p)
        except Exception as e:
            QMessageBox.warning(self, "Nhập JSON", f"Không nhập được (đã huỷ toàn bộ):\n{e}")
            return
        self.changed(None, None)
        QMessageBox.information(self, "Nhập JSON", f"Thêm mới {st['insert']}, cập nhật {st['update']} bản ghi.")

    def import_revit(self):
        if not self._need_db():
            return
        mv = self.db.rows("model_version")
        if not mv:
            QMessageBox.information(self, APP, "Hãy tạo một Phiên bản mô hình trước (nhóm 12. Tệp số).")
            return
        names = [self.db.title("model_version", r) for r in mv]
        name, ok = QInputDialog.getItem(self, "Nhập từ Revit", "Gắn vào phiên bản mô hình:", names, len(names) - 1, False)
        if not ok:
            return
        p, _ = QFileDialog.getOpenFileName(self, "CSV phần tử xuất từ Revit", str(self.db.path.parent), "CSV (*.csv)")
        if not p:
            return
        try:
            r = exchange.import_revit(self.db, p, mv[names.index(name)]["ModelVersionID"])
        except Exception as e:
            QMessageBox.warning(self, "Nhập từ Revit", str(e))
            return
        self.changed(None, None)
        QMessageBox.information(self, "Nhập từ Revit",
                                f"Ghép được {r['matched']} phần tử theo Mark = AssetID.\n"
                                f"Mark không có trong CSDL: {len(r['unmatched_marks'])} "
                                f"{', '.join(r['unmatched_marks'][:8])}\n"
                                f"Cấu kiện chưa có trong mô hình: {len(r['assets_not_in_model'])}")

    def rehash(self):
        if not self._need_db():
            return
        n = 0
        for f in self.db.rows("digital_file"):
            p = self.db.file_path(f["URI"])
            if p is not None and p.is_file():
                self.db.update("digital_file", f["FileID"], {"Checksum": qa.sha256(p), "Size": p.stat().st_size})
                n += 1
        self.changed(None, None)
        self.status(f"Đã tính lại SHA-256 cho {n} tệp")

    def register_files(self):
        if not self._need_db():
            return
        ps, _ = QFileDialog.getOpenFileNames(self, "Đăng ký tệp số", str(self.db.path.parent))
        if not ps:
            return
        cat, ok = QInputDialog.getItem(self, "Loại dữ liệu", "Các tệp này là:", ["Original", "Processed", "Derived"], 0, False)
        if not ok:
            return
        ids = [exchange.register_file(self.db, p, cat, Creator=self.db.user) for p in ps]
        self.changed(None, None)
        self.register.select_table("digital_file")
        self.tabs.setCurrentWidget(self.register)
        self.status(f"Đã đăng ký {len(ids)} tệp (kèm SHA-256)")


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP)
    T.apply_theme(app)
    w = MainWindow(argv[1] if len(argv) > 1 else None)
    w.show()
    return app.exec()
