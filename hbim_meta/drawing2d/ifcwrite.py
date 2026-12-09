"""Ghi mô hình IFC4 (đơn vị mm) từ danh sách cấu kiện: IfcColumn/IfcBeam/IfcMember/IfcSlab/IfcFooting,
hình học khối quét (SweptSolid), Pset_HBIM (AssetID…), vật liệu, nhóm theo gian (IfcZone)."""
from __future__ import annotations

import time

import numpy as np


def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def write_ifc(path, comps, asset_ids: dict, zones: list[str], meta: dict) -> dict:
    """comps: list[Component]; asset_ids: key → AssetID. Trả key → GlobalId."""
    import ifcopenshell
    import ifcopenshell.guid
    f = ifcopenshell.file(schema="IFC4")
    G = ifcopenshell.guid.new
    now = int(time.time())
    person = f.createIfcPerson(FamilyName=meta.get("user") or "HBIM")
    org = f.createIfcOrganization(Name="HBIM Metadata")
    app = f.createIfcApplication(org, "1.0", "HBIM Metadata – dựng tự động từ bản vẽ", "HBIM-META")
    oh = f.createIfcOwnerHistory(f.createIfcPersonAndOrganization(person, org), app, None, "ADDED", None, None, None, now)

    def pt(p):
        return f.createIfcCartesianPoint([float(x) for x in p])

    def d3(v):
        return f.createIfcDirection([float(x) for x in v])
    origin = f.createIfcAxis2Placement3D(pt((0, 0, 0)), d3((0, 0, 1)), d3((1, 0, 0)))
    ctx = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1e-5, origin, None)
    body = f.createIfcGeometricRepresentationSubContext("Body", "Model", None, None, None, None, ctx, None,
                                                        "MODEL_VIEW", None)
    units = f.createIfcUnitAssignment([
        f.createIfcSIUnit(None, "LENGTHUNIT", "MILLI", "METRE"),
        f.createIfcSIUnit(None, "AREAUNIT", None, "SQUARE_METRE"),
        f.createIfcSIUnit(None, "VOLUMEUNIT", None, "CUBIC_METRE"),
        f.createIfcSIUnit(None, "PLANEANGLEUNIT", None, "RADIAN")])
    project = f.createIfcProject(G(), oh, meta.get("project", "HBIM"), None, None, None, None, [ctx], units)
    lp0 = f.createIfcLocalPlacement(None, origin)
    site = f.createIfcSite(G(), oh, meta.get("site", "Di tích"), None, None, lp0, None, None, "ELEMENT",
                           None, None, None, None, None)
    lp1 = f.createIfcLocalPlacement(lp0, origin)
    bld = f.createIfcBuilding(G(), oh, meta.get("building", "Công trình"), None, None, lp1, None, None, "ELEMENT",
                              None, None, None)
    lp2 = f.createIfcLocalPlacement(lp1, origin)
    storey = f.createIfcBuildingStorey(G(), oh, "Tầng 1 (±0.000)", None, None, lp2, None, None, "ELEMENT", 0.0)
    f.createIfcRelAggregates(G(), oh, None, None, project, [site])
    f.createIfcRelAggregates(G(), oh, None, None, site, [bld])
    f.createIfcRelAggregates(G(), oh, None, None, bld, [storey])
    mats = {}
    elems, guids, by_zone, by_mat = [], {}, {}, {}

    def solid(s):
        if s["t"] == "cyl":
            p0, p1 = np.array(s["p0"]), np.array(s["p1"])
            ax = _unit(p1 - p0)
            ref = _unit(np.cross(ax, (1, 0, 0) if abs(ax[0]) < 0.9 else (0, 1, 0)))
            prof = f.createIfcCircleProfileDef("AREA", None, None, float(s["r"]))
            pos = f.createIfcAxis2Placement3D(pt(p0), d3(ax), d3(ref))
            return f.createIfcExtrudedAreaSolid(prof, pos, d3((0, 0, 1)), float(np.linalg.norm(p1 - p0)))
        p0, p1 = np.array(s["p0"]), np.array(s["p1"])
        ax = _unit(p1 - p0)
        wd = np.array(s["wdir"], float)
        wd = _unit(wd - ax * wd.dot(ax))
        prof = f.createIfcRectangleProfileDef("AREA", None, None, float(s["w"]), float(s["h"]))
        pos = f.createIfcAxis2Placement3D(pt(p0), d3(ax), d3(wd))
        return f.createIfcExtrudedAreaSolid(prof, pos, d3((0, 0, 1)), float(np.linalg.norm(p1 - p0)))
    def tess(sl):
        from .geom import merge, solid_vf
        V, F = merge([solid_vf(x, fine=False) for x in sl])
        pts = f.createIfcCartesianPointList3D([[round(float(a), 1) for a in v] for v in V])
        return f.createIfcTriangulatedFaceSet(pts, None, None, [[int(a) + 1 for a in t] for t in F], None)
    for c in comps:
        cls, pre = c.ifc
        if all(s["t"] in ("cyl", "box") for s in c.solids):
            rep = f.createIfcShapeRepresentation(body, "Body", "SweptSolid", [solid(s) for s in c.solids])
        else:
            rep = f.createIfcShapeRepresentation(body, "Body", "Tessellation", [tess(c.solids)])
        shape = f.createIfcProductDefinitionShape(None, None, [rep])
        lp = f.createIfcLocalPlacement(lp2, origin)
        aid = asset_ids[c.key]
        g = G()
        kw = dict(GlobalId=g, OwnerHistory=oh, Name=c.name, Description=c.ctype, ObjectPlacement=lp,
                  Representation=shape, Tag=aid)
        if pre:
            kw["PredefinedType"] = pre
        e = f.create_entity(cls, **kw)
        elems.append(e)
        guids[c.key] = g
        by_zone.setdefault(c.zone, []).append(e)
        by_mat.setdefault(c.material, []).append(e)
        props = [f.createIfcPropertySingleValue(k, None, f.create_entity("IfcLabel", str(v)), None) for k, v in (
            ("AssetID", aid), ("ComponentType", c.ctype), ("TraditionalName", c.name), ("Location", c.location),
            ("DataSource", c.source), ("LOD", "LOD200"), ("Zone", zones[c.zone]), ("System", c.system))]
        pset = f.createIfcPropertySet(G(), oh, "Pset_HBIM", None, props)
        f.createIfcRelDefinesByProperties(G(), oh, None, None, [e], pset)
    f.createIfcRelContainedInSpatialStructure(G(), oh, None, None, elems, storey)
    for m, es in by_mat.items():
        mats[m] = f.createIfcMaterial(m, None, None)
        f.createIfcRelAssociatesMaterial(G(), oh, None, None, es, mats[m])
    for zi, es in by_zone.items():
        z = f.createIfcZone(G(), oh, zones[zi], None, None, None)
        f.createIfcRelAssignsToGroup(G(), oh, None, None, es, None, z)
    f.write(str(path))
    return guids
