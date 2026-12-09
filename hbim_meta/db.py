"""Lớp truy cập CSDL metadata HBIM (SQLite).

- CRUD chung cho mọi bảng trong schema.TABLES, có kiểm tra trường bắt buộc và kiểu dữ liệu.
- Cột quản trị (người tạo/sửa, thời điểm) điền tự động; mọi thay đổi ghi vào change_log
  (trước/sau dạng JSON) để truy vết.
- Sinh mã theo quy ước phân cấp: DTM01 → DTM01-CH → DTM01-CH-GG → DTM01-CH-GG-KGM → DTM01-CH-GG-KGM-XA-023;
  bản ghi sự kiện: DG-2026-001, INT-2026-001, SUR-2026-001, EV-2026-001...
- Truy vấn quan hệ: mọi bản ghi tham chiếu tới một bản ghi (gồm cả bảng trung gian N:M).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
import sqlite3
import unicodedata
from pathlib import Path

from .schema import BY_KEY, GOV_COLS, HIERARCHY, TABLES, T, ddl

SCHEMA_VERSION = "1"
# bản ghi sự kiện mang năm trong mã (DG-2026-001); danh mục thì không (MAT-001)
EVENT_TABLES = {"survey", "damage", "intervention", "evidence", "qa_record"}


class ValidationError(ValueError):
    pass


def recycle(path) -> bool:
    """Đưa tệp vào Thùng rác (Windows); hệ khác thì để nguyên. Trả True nếu tệp đã rời chỗ cũ."""
    import sys
    p = Path(path)
    if not p.exists() or sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class _Op(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    # FO_DELETE; FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI; pFrom kết thúc bằng 2 ký tự rỗng
    op = _Op(None, 3, str(p.resolve()) + "\0", None, 0x0040 | 0x0010 | 0x0004 | 0x0400, False, None, None)
    try:
        ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    except Exception:
        return False
    return not p.exists()


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def unaccent(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def abbrev(text: str, n: int = 3) -> str:
    """'Xà nách' → 'XN', 'Kèo' → 'KEO', 'Cột cái' → 'CC'."""
    words = [w for w in re.split(r"[^A-Za-z0-9]+", unaccent(text or "")) if w]
    if not words:
        return "X"
    if len(words) == 1:
        return words[0][:n].upper()
    return "".join(w[0] for w in words[:n]).upper()


class MetaDB:
    def __init__(self, path: str | Path, user: str = ""):
        self.path = Path(path).resolve()          # luôn tuyệt đối: đường dẫn tệp số tính theo thư mục CSDL
        self.user = user or "không rõ"
        self.con = sqlite3.connect(str(self.path))
        self._free_hint: dict = {}      # (bảng, tiền tố) → số đã cấp gần nhất, để khỏi quét lại cả bảng mỗi lần
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.execute("PRAGMA journal_mode = WAL")
        for s in ddl():
            self.con.execute(s)
        self._migrate()
        self.con.execute("INSERT OR IGNORE INTO meta_info VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        self.con.execute("INSERT OR IGNORE INTO meta_info VALUES ('created_at', ?)", (now(),))
        self.con.commit()
        self._tx = 0
        try:
            self._repair_uris()
        except Exception:
            pass

    def close(self):
        self.con.close()

    # ── đường dẫn tệp số ────────────────────────────────────────────────────────────────────
    def file_uri(self, path) -> str:
        """URI để lưu: tương đối theo thư mục CSDL nếu tệp nằm trong đó (chép cả thư mục đi vẫn mở được),
        ngược lại là đường dẫn tuyệt đối."""
        p = Path(path).resolve()
        try:
            return str(p.relative_to(self.path.parent))
        except ValueError:
            return str(p)

    def file_path(self, uri) -> Path | None:
        """Tìm tệp từ URI đã lưu. Chấp nhận cả URI cũ bị lưu tương đối theo thư mục làm việc (vd.
        'data/metadata/X_tep/...'): thử bỏ dần các thư mục đầu cho tới khi khớp trong thư mục CSDL."""
        if not uri:
            return None
        p = Path(uri)
        if p.is_absolute():
            return p
        base = self.path.parent
        parts = p.parts
        for i in range(len(parts)):
            q = base.joinpath(*parts[i:])
            if q.exists():
                return q
        return base / p

    def _repair_uris(self):
        """Sửa URI tương đối bị lưu sai gốc (bản cũ mở CSDL bằng đường dẫn tương đối)."""
        base = self.path.parent
        for tab, pk in (("digital_file", "FileID"), ("file_version", "VersionID")):
            if tab not in BY_KEY:
                continue
            pk = BY_KEY[tab].pk
            for r in self.con.execute(f'SELECT "{pk}", "URI" FROM "{tab}"').fetchall():
                uri = r["URI"]
                if not uri or Path(uri).is_absolute() or (base / uri).exists():
                    continue
                q = self.file_path(uri)
                if q is not None and q.exists():
                    self.update(tab, r[pk], {"URI": self.file_uri(q)})

    def _migrate(self):
        """CSDL tạo bằng lược đồ cũ: bổ sung các cột mới (không xoá, không đổi cột có sẵn)."""
        for t in TABLES:
            have = {r[1] for r in self.con.execute(f'PRAGMA table_info("{t.key}")')}
            want = t.cols + (GOV_COLS if t.gov else [])
            for c in want:
                if c not in have:
                    f = next((x for x in t.fields if x.name == c), None)
                    typ = {"int": "INTEGER", "real": "REAL"}.get(f.type, "TEXT") if f else "TEXT"
                    self.con.execute(f'ALTER TABLE "{t.key}" ADD COLUMN "{c}" {typ}')

    # ── giao dịch ───────────────────────────────────────────────────────────────────────────
    @contextlib.contextmanager
    def tx(self):
        self._tx += 1
        try:
            yield
            if self._tx == 1:
                self.con.commit()
        except Exception:
            if self._tx == 1:
                self.con.rollback()
            raise
        finally:
            self._tx -= 1

    def _commit(self):
        if self._tx == 0:
            self.con.commit()

    # ── đọc ─────────────────────────────────────────────────────────────────────────────────
    def rows(self, table: str, where: str = "", params=(), order: str | None = None) -> list[dict]:
        t = BY_KEY[table]
        sql = f'SELECT * FROM "{t.key}"'
        if where:
            sql += " WHERE " + where
        sql += f' ORDER BY {order or chr(34) + t.pk + chr(34)}'
        return [dict(r) for r in self.con.execute(sql, params)]

    def get(self, table: str, rid) -> dict | None:
        t = BY_KEY[table]
        r = self.con.execute(f'SELECT * FROM "{t.key}" WHERE "{t.pk}"=?', (rid,)).fetchone()
        return dict(r) if r else None

    def count(self, table: str) -> int:
        return self.con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]

    def title(self, table: str, rid_or_rec) -> str:
        t = BY_KEY[table]
        rec = rid_or_rec if isinstance(rid_or_rec, dict) else self.get(table, rid_or_rec)
        if not rec:
            return f"{rid_or_rec} (không tồn tại)"
        if t.link:
            a, ca, b, cb = t.link
            return f"{rec.get(ca)} ↔ {rec.get(cb)}"
        name = rec.get(t.title) if t.title else None
        return f"{rec[t.pk]} — {name}" if name else str(rec[t.pk])

    def children(self, table: str, parent_id) -> list[dict]:
        """Bản ghi con trực tiếp trong cây phân cấp không gian."""
        i = HIERARCHY.index(table)
        if i + 1 >= len(HIERARCHY):
            return []
        child = BY_KEY[HIERARCHY[i + 1]]
        if table == "system":       # cấu kiện gốc của hệ (không có cấu kiện cha)
            return self.rows("asset", '"SystemID"=? AND ("ParentID" IS NULL OR "ParentID"=\'\')', (parent_id,),
                             order="rowid")
        return self.rows(child.key, f'"{child.hier}"=?', (parent_id,), order="rowid")   # thứ tự tạo = không gian

    def sub_assets(self, asset_id) -> list[dict]:
        return self.rows("asset", '"ParentID"=?', (asset_id,), order="rowid")

    def ancestors(self, table: str, rid) -> list[tuple[str, dict]]:
        """Chuỗi cha từ dự án xuống bản ghi (gồm cả bản ghi)."""
        chain = []
        rec = self.get(table, rid)
        guard = 0
        while rec and guard < 64:
            chain.append((table, rec))
            guard += 1
            if table == "asset" and rec.get("ParentID"):
                rec = self.get("asset", rec["ParentID"])
                continue
            t = BY_KEY[table]
            if not t.hier:
                break
            table = BY_KEY[table].f(t.hier).fk
            rec = self.get(table, chain[-1][1][t.hier])
        return list(reversed(chain))

    def referencing(self, table: str, rid) -> list[tuple[T, str, list[dict]]]:
        """Mọi (bảng, cột, các dòng) có khoá ngoại trỏ tới bản ghi này."""
        out = []
        for t in TABLES:
            for f in t.fields:
                if f.type == "fk" and f.fk == table:
                    rs = self.rows(t.key, f'"{f.name}"=?', (rid,))
                    if rs:
                        out.append((t, f.name, rs))
        return out

    def related(self, table: str, rid) -> dict[str, list[dict]]:
        """Hồ sơ liên kết: khoá = tên bảng đích; với bảng trung gian, dòng được bổ sung bản ghi phía bên kia
        (khoá '_other') để giao diện hiển thị trực tiếp."""
        out: dict[str, list[dict]] = {}
        for t, col, rs in self.referencing(table, rid):
            if t.link:
                a, ca, b, cb = t.link
                other_tab, other_col = (b, cb) if col == ca else (a, ca)
                for r in rs:
                    r = dict(r)
                    r["_link"] = t.key
                    r["_other"] = self.get(other_tab, r[other_col]) or {}
                    r["_other_table"] = other_tab
                    out.setdefault(other_tab, []).append(r)
            else:
                for r in rs:
                    r = dict(r)
                    r["_via"] = col
                    out.setdefault(t.key, []).append(r)
        return out

    def dependents_count(self, table: str, rid, _seen=None) -> dict[str, int]:
        """Số bản ghi sẽ bị xoá dây chuyền (ON DELETE CASCADE) nếu xoá bản ghi này."""
        _seen = _seen if _seen is not None else set()
        out: dict[str, int] = {}
        for t in TABLES:
            for f in t.fields:
                if f.type == "fk" and f.fk == table and f.required:
                    for r in self.rows(t.key, f'"{f.name}"=?', (rid,)):
                        key = (t.key, r[t.pk])
                        if key in _seen:
                            continue
                        _seen.add(key)
                        out[t.label] = out.get(t.label, 0) + 1
                        for k, v in self.dependents_count(t.key, r[t.pk], _seen).items():
                            out[k] = out.get(k, 0) + v
        return out

    # ── kiểm tra & chuẩn hoá giá trị ───────────────────────────────────────────────────────
    def clean(self, table: str, rec: dict, partial=False) -> dict:
        t = BY_KEY[table]
        out, errs = {}, []
        for f in t.fields:
            if f.name not in rec:
                if f.required and not partial and f.name != t.pk:
                    errs.append(f"Thiếu “{f.label}”")
                continue
            v = rec[f.name]
            if isinstance(v, str):
                v = v.strip()
            if v in ("", None):
                if f.required and f.name != t.pk:
                    errs.append(f"Thiếu “{f.label}”")
                out[f.name] = None
                continue
            try:
                if f.type == "int":
                    v = int(float(str(v).replace(",", ".")))
                elif f.type == "real":
                    v = float(str(v).replace(",", "."))
                elif f.type == "date":
                    v = str(v)[:10]
                    dt.date.fromisoformat(v)
                elif f.type == "choice" and f.choices and v not in f.choices:
                    errs.append(f"“{f.label}”: giá trị “{v}” không có trong danh mục")
                elif f.type == "fk":
                    if not self.get(f.fk, v):
                        errs.append(f"“{f.label}”: không tìm thấy {BY_KEY[f.fk].label} “{v}”")
            except ValueError:
                errs.append(f"“{f.label}”: giá trị “{v}” sai kiểu ({f.type})")
            out[f.name] = v
        if table == "asset" and out.get("ParentID") and out.get("ParentID") == rec.get("AssetID"):
            errs.append("Cấu kiện không thể là cha của chính nó")
        if table == "component_relation" and out.get("SourceAssetID") and \
                out.get("SourceAssetID") == out.get("TargetAssetID"):
            errs.append("Quan hệ phải nối hai cấu kiện khác nhau")
        if errs:
            raise ValidationError("\n".join(errs))
        return out

    # ── sinh mã ─────────────────────────────────────────────────────────────────────────────
    def next_id(self, table: str, rec: dict | None = None) -> str:
        """Mã mới theo quy ước. rec dùng để lấy mã cha / loại cấu kiện."""
        t = BY_KEY[table]
        rec = rec or {}
        parent = rec.get("ParentID") if table == "asset" and rec.get("ParentID") else \
            (rec.get(t.hier) if t.hier else None)
        if table == "site":          # di tích là gốc của hệ mã: 'Đình Tây Mỗ' → DTM01
            return self._first_free(table, abbrev(rec.get("Name") or "DT", 3), 2)
        if parent and table in HIERARCHY[1:]:
            if table == "asset":
                code = abbrev(rec.get("ComponentType") or "CK", 2)
                base, width = f"{parent}-{code}-", 3
            elif table == "component_face":
                base, width = f"{parent}-F", 1
                return self._first_free(table, base, width, letters=True)
            else:
                name = {"site": rec.get("Name"), "building": rec.get("BuildingName"),
                        "zone": rec.get("ZoneName"), "system": rec.get("Name")}.get(table)
                code = abbrev(name, 3) if name else t.prefix
                base = f"{parent}-{code}"
                if not self.get(table, base):
                    return base
                base, width = base, 2
            return self._first_free(table, base, width)
        if table == "project":
            return self._first_free(table, "PRJ", 2)
        if t.link:
            return self._first_free(table, f"{t.prefix}-", 5)
        if table not in EVENT_TABLES:          # danh mục: MAT-001, GEO-001, FILE-001...
            return self._first_free(table, f"{t.prefix}-", 3)
        year = dt.date.today().year
        return self._first_free(table, f"{t.prefix}-{year}-", 3)

    def _first_free(self, table, base, width, letters=False):
        t = BY_KEY[table]
        if letters:
            for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                if not self.get(table, base + ch):
                    return base + ch
        key = (table, base)
        n = self._free_hint.get(key)
        if n is not None:
            # đã quét trước đó: mọi số nhỏ hơn đều đã dùng (xoá bản ghi thì xoá gợi ý) → chỉ dò tiếp từ đây
            while self.get(table, f"{base}{n:0{width}d}"):
                n += 1
        else:
            like = self.con.execute(f'SELECT "{t.pk}" FROM "{t.key}" WHERE "{t.pk}" LIKE ?',
                                    (base.replace("%", "") + "%",)).fetchall()
            pat = re.compile(re.escape(base) + r"(\d+)")
            used = set()
            for (v,) in like:
                m = pat.fullmatch(v)
                if m:
                    used.add(int(m.group(1)))
            n = 1
            while n in used:
                n += 1
        self._free_hint[key] = n
        return f"{base}{n:0{width}d}"

    # ── ghi ─────────────────────────────────────────────────────────────────────────────────
    def _log(self, table, rid, action, before=None, after=None):
        self.con.execute("INSERT INTO change_log(At, User, TableName, RecordID, Action, Before, After) "
                         "VALUES (?,?,?,?,?,?,?)",
                         (now(), self.user, table, str(rid), action,
                          json.dumps(before, ensure_ascii=False) if before else None,
                          json.dumps(after, ensure_ascii=False) if after else None))

    def insert(self, table: str, rec: dict) -> str:
        t = BY_KEY[table]
        data = self.clean(table, rec)
        rid = data.get(t.pk) or self.next_id(table, data)
        if self.get(table, rid):
            raise ValidationError(f"Mã “{rid}” đã tồn tại trong {t.label}")
        data[t.pk] = rid
        if t.gov:
            data.update(CreatedBy=self.user, CreatedAt=now(), ModifiedBy=self.user, ModifiedAt=now())
        cols = list(data)
        with self.tx():
            self.con.execute(f'INSERT INTO "{t.key}" ({",".join(chr(34) + c + chr(34) for c in cols)}) '
                             f'VALUES ({",".join("?" * len(cols))})', [data[c] for c in cols])
            self._log(table, rid, "Tạo mới", None, data)
        return rid

    def update(self, table: str, rid, rec: dict) -> str:
        t = BY_KEY[table]
        old = self.get(table, rid)
        if not old:
            raise ValidationError(f"Không tìm thấy {t.label} “{rid}”")
        merged = {k: old.get(k) for k in t.cols}
        merged.update({k: v for k, v in rec.items() if k in t.cols})
        data = self.clean(table, merged)
        if not data.get(t.pk):
            data[t.pk] = rid
        new_id = data[t.pk]
        if new_id != rid and self.get(table, new_id):
            raise ValidationError(f"Mã “{new_id}” đã tồn tại")
        if table == "asset" and data.get("ParentID"):
            # chặn vòng lặp cha-con
            p, seen = data["ParentID"], {new_id, rid}
            while p:
                if p in seen:
                    raise ValidationError("Cấu kiện cha tạo thành vòng lặp")
                seen.add(p)
                pr = self.get("asset", p)
                p = pr.get("ParentID") if pr else None
        changed = {k: v for k, v in data.items() if old.get(k) != v}
        if not changed:
            return rid
        if t.gov:
            changed.update(ModifiedBy=self.user, ModifiedAt=now())
        with self.tx():
            self.con.execute(f'UPDATE "{t.key}" SET {",".join(chr(34) + c + chr(34) + "=?" for c in changed)} '
                             f'WHERE "{t.pk}"=?', [*changed.values(), rid])
            if new_id != rid:
                self._free_hint.clear()
            self._log(table, new_id, "Đổi mã" if new_id != rid else "Sửa",
                      {k: old.get(k) for k in changed if k not in GOV_COLS},
                      {k: v for k, v in changed.items() if k not in GOV_COLS})
        return new_id

    def delete(self, table: str, rid):
        """Xoá bản ghi (khoá ngoại bắt buộc xoá dây chuyền). Xoá công trình / di tích thì xoá kèm mô hình dựng
        tự động của nó (xem auto_model_records) và đưa tệp mô hình vào Thùng rác (trash_files)."""
        old = self.get(table, rid)
        if not old:
            return
        extra, files = self.auto_model_records(table, rid)
        t = BY_KEY[table]
        with self.tx():
            self.con.execute(f'DELETE FROM "{t.key}" WHERE "{t.pk}"=?', (rid,))
            self._log(table, rid, "Xoá", old, None)
            for t2, r2 in extra:
                o2 = self.get(t2, r2)
                if o2:
                    self.con.execute(f'DELETE FROM "{t2}" WHERE "{BY_KEY[t2].pk}"=?', (r2,))
                    self._log(t2, r2, "Xoá", o2, None)
        self._free_hint.clear()                  # có chỗ trống mới → lần sau quét lại
        if self.trash_files:
            for p in files:
                recycle(p)

    # ── mô hình dựng tự động đi kèm công trình ───────────────────────────────────────────────
    trash_files = True                           # xoá công trình thì đưa tệp mô hình tự động vào Thùng rác

    def auto_model_records(self, table: str, rid) -> tuple[list[tuple[str, str]], list[Path]]:
        """Bản ghi + tệp do “Nhập bản vẽ → HBIM” sinh cho công trình (hoặc mọi công trình của di tích): phiên bản
        mô hình, hình học, tệp IFC / .hbim3d.json, chứng cứ bản vẽ chỉ dùng cho công trình này. Chúng không có
        khoá ngoại tới công trình nên ON DELETE CASCADE không tới — trả về để xoá kèm (theo thứ tự xoá an toàn)."""
        if table == "site":
            bids = [b["BuildingID"] for b in self.rows("building", '"SiteID"=?', (rid,))]
        elif table == "building":
            bids = [rid] if self.get("building", rid) else []
        else:
            return [], []
        mvs, geos, fids, evs, files = [], [], [], [], []
        allf = self.rows("digital_file")
        for bid in bids:
            mine = [f for f in allf if str(f.get("FileName") or "").startswith(f"{bid}_tu_dong_")]
            ids = {f["FileID"] for f in mine}
            for mv in self.rows("model_version"):
                if (str(mv.get("Revision") or "").startswith(f"{bid}-AUTO-") or mv.get("FileID") in ids) \
                        and not self.rows("intervention", '"ModelVersionID"=?', (mv["ModelVersionID"],)):
                    mvs.append(mv["ModelVersionID"])
            geos += [g["GeometryID"] for g in self.rows("geometry") if g.get("FileID") in ids]
            # chứng cứ: ghi trong tệp .hbim3d.json (cả trang tham khảo) + chứng cứ gắn với cấu kiện của công trình;
            # chỉ xoá khi nó không được dùng ở chỗ nào khác
            own = {r[0] for r in self.con.execute(
                'SELECT a."AssetID" FROM "asset" a JOIN "system" s ON s."SystemID"=a."SystemID" '
                'JOIN "zone" z ON z."ZoneID"=s."ZoneID" WHERE z."BuildingID"=?', (bid,))}
            cand = set()
            for f in mine:
                p = self.file_path(f.get("URI"))
                if p is not None and p.exists():
                    files.append(p)
                    if p.name.endswith(".hbim3d.json"):
                        try:
                            cand |= set(json.loads(p.read_text(encoding="utf-8")).get("evidences") or [])
                        except Exception:
                            pass
            if own:
                q = ",".join("?" * len(own))
                cand |= {r[0] for r in self.con.execute(
                    f'SELECT DISTINCT "EvidenceID" FROM "asset_evidence" WHERE "AssetID" IN ({q})', list(own))}
            for e in sorted(cand):
                if not self.get("evidence", e):
                    continue
                if all(t2.key == "asset_evidence" and all(r["AssetID"] in own for r in rs)
                       for t2, _col, rs in self.referencing("evidence", e)):
                    evs.append(e)
            fids += sorted(ids)
        extra = [("model_version", i) for i in mvs] + [("geometry", i) for i in geos] + \
                [("evidence", i) for i in evs] + [("digital_file", i) for i in fids]
        return list(dict.fromkeys(extra)), list(dict.fromkeys(files))

    def link(self, link_table: str, a_id, b_id, extra: dict | None = None) -> str:
        t = BY_KEY[link_table]
        a, ca, b, cb = t.link
        rec = {ca: a_id, cb: b_id, **(extra or {})}
        return self.insert(link_table, rec)

    # ── lịch sử & tìm kiếm ──────────────────────────────────────────────────────────────────
    def history(self, table: str | None = None, rid=None, limit=500) -> list[dict]:
        sql, p = "SELECT * FROM change_log", []
        if table:
            sql += " WHERE TableName=? AND RecordID=?"
            p = [table, str(rid)]
        sql += " ORDER BY LogID DESC LIMIT ?"
        p.append(limit)
        return [dict(r) for r in self.con.execute(sql, p)]

    def search(self, text: str, limit=300) -> list[tuple[str, str, str, str]]:
        """Tìm không dấu trên mọi trường văn bản. Trả (bảng, mã, tiêu đề, trường khớp)."""
        q = unaccent(text).lower().strip()
        if not q:
            return []
        out = []
        for t in TABLES:
            for r in self.rows(t.key):
                for f in t.fields:
                    v = r.get(f.name)
                    if v is not None and q in unaccent(str(v)).lower():
                        out.append((t.key, r[t.pk], self.title(t.key, r), f.label))
                        break
                if len(out) >= limit:
                    return out
        return out

    def stats(self) -> dict[str, int]:
        return {t.key: self.count(t.key) for t in TABLES}

    def info(self, key: str) -> str | None:
        r = self.con.execute("SELECT Value FROM meta_info WHERE Key=?", (key,)).fetchone()
        return r[0] if r else None
