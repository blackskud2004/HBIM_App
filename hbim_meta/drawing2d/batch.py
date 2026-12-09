"""Phân tích hàng loạt nhiều bản vẽ / nhiều trang: chạy song song nhiều tiến trình và lưu đệm kết quả.

Mỗi việc là (đường dẫn, trang, tỉ lệ). Kết quả phân tích (không kèm nét vẽ) được lưu đệm trên đĩa theo
đường dẫn + kích thước + thời điểm sửa tệp, nên phân tích lại (đổi vai trò, thêm tệp) không phải đọc lại.
Module này không dùng Qt để chạy được trong tiến trình con."""
from __future__ import annotations

import hashlib
import os
import pickle
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

from .analyze import Analysis, analyze
from .reader import read_any

CACHE_VER = 3                     # tăng khi đổi thuật toán đọc / phân tích để bỏ đệm cũ
POOL_MIN_JOBS = 6                 # ít việc hơn thì chạy ngay trong tiến trình hiện tại (khỏi tốn thời gian khởi động)


def cache_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / "HBIM_Meta" / "cache_ban_ve"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _key(path, page, scale) -> str:
    p = Path(path).resolve()
    st = p.stat()
    raw = f"{CACHE_VER}|{p}|{st.st_size}|{st.st_mtime_ns}|{page}|{scale}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def cached(path, page, scale) -> Analysis | None:
    try:
        f = cache_dir() / f"{_key(path, page, scale)}.pkl"
        if f.exists():
            with open(f, "rb") as fh:
                return pickle.load(fh)
    except Exception:
        pass
    return None


def _store(path, page, scale, a: Analysis):
    try:
        f = cache_dir() / f"{_key(path, page, scale)}.pkl"
        tmp = f.with_suffix(".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump(a, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, f)
    except Exception:
        pass


def analyze_page(path, page, scale) -> Analysis:
    """Đọc + phân tích một trang (chạy được trong tiến trình con). Có lưu đệm."""
    a = cached(path, page, scale)
    if a is None:
        a = analyze(read_any(path, page or 0), scale)
        _store(path, page, scale, a)
    return a


def _job(args):
    i, path, page, scale = args
    try:
        return i, analyze_page(path, page, scale), None
    except Exception as e:                       # trả lỗi về, không làm hỏng cả lượt
        return i, None, f"{type(e).__name__}: {e}"


def workers() -> int:
    return max(1, min((os.cpu_count() or 2) - 1, 8))


def run_jobs(jobs, on_result, cancelled=lambda: False, n_workers: int | None = None):
    """jobs: [(id, path, page, scale)]. on_result(id, Analysis | None, lỗi | None) gọi khi xong từng việc
    (đệm có sẵn trả về ngay). Dừng sớm khi cancelled() trả True. Trả số việc đã xong."""
    todo, done = [], 0
    for j in jobs:
        if cancelled():
            return done
        try:
            a = cached(j[1], j[2], j[3])
        except Exception:
            a = None
        if a is not None:
            on_result(j[0], a, None)
            done += 1
        else:
            todo.append(j)
    if not todo:
        return done
    n = n_workers or workers()
    if len(todo) < POOL_MIN_JOBS or n == 1:
        for j in todo:
            if cancelled():
                return done
            on_result(*_job(j))
            done += 1
        return done
    with ProcessPoolExecutor(max_workers=min(n, len(todo))) as ex:
        pending = {ex.submit(_job, j) for j in todo}
        try:
            while pending:
                fin, pending = wait(pending, timeout=0.2, return_when=FIRST_COMPLETED)
                for f in fin:
                    on_result(*f.result())
                    done += 1
                if cancelled():
                    for f in pending:
                        f.cancel()
                    break
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
    return done


def clear_cache() -> int:
    n = 0
    for f in cache_dir().glob("*.pkl"):
        try:
            f.unlink()
            n += 1
        except OSError:
            pass
    return n
