"""Tạo lưới tam giác (PyVista) từ mô tả khối của cấu kiện — dùng cho xem 3D."""
from __future__ import annotations

import numpy as np

from .geom import merge, solid_vf


def _poly(V, F):
    import pyvista as pv
    if not len(F):
        return None
    faces = np.hstack([np.full((len(F), 1), 3), F]).ravel()
    return pv.PolyData(np.asarray(V, float), faces)


def solid_mesh(s):
    try:
        V, F = solid_vf(s)
    except Exception:
        return None
    return _poly(V, F)


def asset_mesh(solids):
    parts = []
    for s in solids:
        try:
            parts.append(solid_vf(s))
        except Exception:
            continue
    V, F = merge(parts)
    return _poly(V, F)


def load_model(path_json):
    """Đọc tệp *.hbim3d.json: {asset_id: {"solids": [...], "type": ..., "source": ...}}."""
    import json
    from pathlib import Path
    return json.loads(Path(path_json).read_text(encoding="utf-8"))
