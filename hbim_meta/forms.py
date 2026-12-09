"""Biểu mẫu nhập liệu sinh tự động từ lược đồ."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QDoubleValidator, QIntValidator
from PySide6.QtWidgets import (QCalendarWidget, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from .db import MetaDB, ValidationError
from .schema import BY_KEY, GOV_COLS, GOV_LABELS, F


class FkCombo(QComboBox):
    """Chọn bản ghi tham chiếu: gõ để lọc (không dấu không cần), hiển thị 'mã — tên'."""

    def __init__(self, db: MetaDB, f: F, exclude=None):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.addItem("", None)
        t = BY_KEY[f.fk]
        for r in db.rows(t.key):
            if r[t.pk] == exclude:
                continue
            self.addItem(db.title(t.key, r), r[t.pk])
        c = QCompleter(self.model(), self)
        c.setFilterMode(Qt.MatchContains)
        c.setCaseSensitivity(Qt.CaseInsensitive)
        self.setCompleter(c)
        self.setMinimumWidth(380)

    def value(self):
        txt = self.currentText().strip()
        if not txt:
            return None
        i = self.findText(txt)
        if i >= 0:
            return self.itemData(i)
        for j in range(self.count()):           # gõ trực tiếp mã
            if self.itemData(j) == txt:
                return txt
        return txt                               # để lớp CSDL báo lỗi “không tìm thấy”

    def set_value(self, v):
        if v in (None, ""):
            self.setCurrentIndex(0)
            return
        for j in range(self.count()):
            if self.itemData(j) == v:
                self.setCurrentIndex(j)
                return
        self.setEditText(str(v))


class DateEdit(QWidget):
    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("YYYY-MM-DD")
        self.edit.setMaximumWidth(130)
        b = QToolButton()
        b.setText("📅")
        b.clicked.connect(self._pick)
        t = QToolButton()
        t.setText("Hôm nay")
        t.clicked.connect(lambda: self.edit.setText(QDate.currentDate().toString("yyyy-MM-dd")))
        lay.addWidget(self.edit)
        lay.addWidget(b)
        lay.addWidget(t)
        lay.addStretch()

    def _pick(self):
        d = QDialog(self)
        d.setWindowTitle("Chọn ngày")
        cal = QCalendarWidget()
        cur = QDate.fromString(self.edit.text(), "yyyy-MM-dd")
        if cur.isValid():
            cal.setSelectedDate(cur)
        cal.activated.connect(d.accept)
        v = QVBoxLayout(d)
        v.addWidget(cal)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Chọn")
        bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec():
            self.edit.setText(cal.selectedDate().toString("yyyy-MM-dd"))

    def value(self):
        return self.edit.text().strip() or None

    def set_value(self, v):
        self.edit.setText("" if v is None else str(v)[:10])


class PathEdit(QWidget):
    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        b = QToolButton()
        b.setText("…")
        b.clicked.connect(self._browse)
        lay.addWidget(self.edit)
        lay.addWidget(b)

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Chọn tệp", str(Path(self.edit.text()).parent) if self.edit.text() else "")
        if p:
            self.edit.setText(p)

    def value(self):
        return self.edit.text().strip() or None

    def set_value(self, v):
        self.edit.setText("" if v is None else str(v))


class RecordDialog(QDialog):
    """Thêm / sửa một bản ghi của bảng bất kỳ. prefill: giá trị điền sẵn (vd. khoá cha); locked: không cho sửa."""

    def __init__(self, db: MetaDB, table: str, rid=None, prefill=None, locked=(), parent=None, readonly=False):
        super().__init__(parent)
        self.db, self.t, self.rid, self.readonly = db, BY_KEY[table], rid, readonly
        self.result_id = None
        rec = db.get(table, rid) if rid else {}
        rec = {**(rec or {}), **(prefill or {})}
        self.setWindowTitle(("Xem " if readonly else "Sửa " if rid else "Thêm ") + self.t.label)
        self.resize(720, min(860, 160 + 38 * len(self.t.fields)))
        outer = QVBoxLayout(self)
        head = QLabel(f"<b>{self.t.label}</b> <span style='color:#777'>· nhóm {self.t.group}</span>")
        outer.addWidget(head)
        area = QScrollArea()
        area.setWidgetResizable(True)
        host = QWidget()
        form = QFormLayout(host)
        form.setLabelAlignment(Qt.AlignRight)
        self.w = {}
        for f in self.t.fields:
            w = self._widget(f, rid)
            self.w[f.name] = w
            self._set(f, w, rec.get(f.name))
            lab = QLabel(f.label + (" <span style='color:#b00020'>*</span>" if f.required and f.name != self.t.pk else ""))
            lab.setTextFormat(Qt.RichText)
            if f.help:
                lab.setToolTip(f.help)
                w.setToolTip(f.help)
            if f.name in locked or readonly:
                w.setEnabled(False)
            if f.name == self.t.pk:
                row = QWidget()
                hl = QHBoxLayout(row)
                hl.setContentsMargins(0, 0, 0, 0)
                hl.addWidget(w)
                if not readonly:
                    g = QPushButton("Sinh mã theo quy ước")
                    g.clicked.connect(self._gen_id)
                    hl.addWidget(g)
                form.addRow(lab, row)
            else:
                form.addRow(lab, w)
        if rid and self.t.gov and rec:
            gov = " · ".join(f"{GOV_LABELS[c]}: {rec.get(c) or '—'}" for c in GOV_COLS)
            g = QLabel(gov)
            g.setObjectName("muted")
            g.setWordWrap(True)
            form.addRow("Quản trị", g)
        area.setWidget(host)
        outer.addWidget(area)
        bb = QDialogButtonBox((QDialogButtonBox.Close) if readonly else (QDialogButtonBox.Save | QDialogButtonBox.Cancel))
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        for sb, txt in ((QDialogButtonBox.Save, "Lưu"), (QDialogButtonBox.Cancel, "Huỷ"), (QDialogButtonBox.Close, "Đóng")):
            btn = bb.button(sb)
            if btn:
                btn.setText(txt)
                if sb == QDialogButtonBox.Save:
                    btn.setProperty("role", "primary")
        outer.addWidget(bb)

    def _widget(self, f: F, rid):
        if f.name == self.t.pk:
            w = QLineEdit()
            w.setPlaceholderText("(để trống: tự sinh theo quy ước khi lưu)")
            return w
        if f.type == "longtext":
            w = QPlainTextEdit()
            w.setFixedHeight(64)
            return w
        if f.type == "choice":
            w = QComboBox()
            w.addItem("")
            w.addItems(list(f.choices))
            return w
        if f.type == "fk":
            return FkCombo(self.db, f, exclude=rid if f.fk == self.t.key else None)
        if f.type == "date":
            return DateEdit()
        if f.type == "path":
            return PathEdit()
        w = QLineEdit()
        if f.type == "int":
            w.setValidator(QIntValidator())
        elif f.type == "real":
            v = QDoubleValidator()
            v.setNotation(QDoubleValidator.StandardNotation)
            w.setValidator(v)
        return w

    def _set(self, f, w, v):
        if isinstance(w, (FkCombo, DateEdit, PathEdit)):
            w.set_value(v)
        elif isinstance(w, QPlainTextEdit):
            w.setPlainText("" if v is None else str(v))
        elif isinstance(w, QComboBox):
            if v and w.findText(str(v)) < 0:
                w.addItem(str(v))
            w.setCurrentText("" if v is None else str(v))
        else:
            if isinstance(v, float) and v.is_integer():
                v = int(v)
            w.setText("" if v is None else str(v))

    def _get(self, w):
        if isinstance(w, (FkCombo, DateEdit, PathEdit)):
            return w.value()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text()

    def values(self) -> dict:
        return {name: self._get(w) for name, w in self.w.items()}

    def _gen_id(self):
        vals = {k: v for k, v in self.values().items() if v not in ("", None)}
        try:
            self.w[self.t.pk].setText(self.db.next_id(self.t.key, vals))
        except Exception as e:
            QMessageBox.warning(self, "Sinh mã", str(e))

    def _save(self):
        vals = self.values()
        try:
            if self.rid:
                self.result_id = self.db.update(self.t.key, self.rid, vals)
            else:
                self.result_id = self.db.insert(self.t.key, vals)
        except ValidationError as e:
            QMessageBox.warning(self, "Dữ liệu chưa hợp lệ", str(e))
            return
        except Exception as e:  # lỗi ràng buộc SQLite...
            QMessageBox.critical(self, "Không lưu được", str(e))
            return
        self.accept()
