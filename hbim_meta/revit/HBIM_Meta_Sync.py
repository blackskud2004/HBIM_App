# -*- coding: utf-8 -*-
"""Dynamo (Revit 2026, CPython3) — đồng bộ HBIM Metadata ↔ Revit qua Mark = AssetID.
CHƯA chạy thử trong Revit — kiểm tra trên bản sao mô hình trước.

Cách dùng: tạo nút Python Script trong Dynamo, dán toàn bộ tệp này.
  IN[0] = đường dẫn CSV tham số do HBIM Metadata xuất (Xuất / nhập → Xuất tham số cho Revit)
  IN[1] = đường dẫn CSV để ghi danh sách phần tử (nhập ngược vào HBIM Metadata: ElementId, Mark, IfcGuid)
Tham số chia sẻ (Shared Parameters, kiểu Text, gán cho các Category cần thiết) phải có tên trùng cột CSV:
  HBIM_ComponentType, HBIM_TraditionalName, HBIM_ModelStatus, HBIM_Authenticity, HBIM_LOD, HBIM_LOI,
  HBIM_Materials, HBIM_DamageCount, HBIM_MaxSeverity, HBIM_Interventions, HBIM_Completeness, HBIM_MetadataURI
Tham số nào không có trên phần tử thì bỏ qua.
"""
import csv

import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitServices")
from Autodesk.Revit.DB import BuiltInParameter, FilteredElementCollector  # noqa: E402
from RevitServices.Persistence import DocumentManager  # noqa: E402
from RevitServices.Transactions import TransactionManager  # noqa: E402

doc = DocumentManager.Instance.CurrentDBDocument
src, out_csv = IN[0], IN[1]  # noqa: F821

with open(src, encoding="utf-8-sig") as f:
    rows = {r["Mark"]: r for r in csv.DictReader(f)}

FIELDS = ["ComponentType", "TraditionalName", "ModelStatus", "Authenticity", "LOD", "LOI", "Materials",
          "DamageCount", "MaxSeverity", "Interventions", "Completeness", "MetadataURI"]
written, listing = 0, []
TransactionManager.Instance.EnsureInTransaction(doc)
for el in FilteredElementCollector(doc).WhereElementIsNotElementType():
    p = el.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
    mark = p.AsString() if p else None
    if not mark:
        continue
    g = el.get_Parameter(BuiltInParameter.IFC_GUID)
    listing.append({"ElementId": str(el.Id.Value), "Mark": mark, "IfcGuid": g.AsString() if g else "",
                    "Category": el.Category.Name if el.Category else ""})
    r = rows.get(mark)
    if not r:
        continue
    for k in FIELDS:
        prm = el.LookupParameter("HBIM_" + k)
        if prm and not prm.IsReadOnly:
            prm.Set(str(r.get(k, "")))
    written += 1
TransactionManager.Instance.TransactionTaskDone()

if out_csv:
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, ["ElementId", "Mark", "IfcGuid", "Category"])
        w.writeheader()
        w.writerows(listing)

OUT = "Đã ghi tham số cho %d phần tử; liệt kê %d phần tử có Mark" % (written, len(listing))
