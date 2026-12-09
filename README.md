> Cài đặt nhanh (Windows): cần Python 3.12 và [uv](https://docs.astral.sh/uv/). Tải repo về, bấm đúp `run.bat`.
> Lần đầu `run.bat` tự tạo `.venv` và cài thư viện (cần mạng). Kiểm thử:
> `.venv\Scripts\python tests\test_hbim_meta.py` và `.venv\Scripts\python tests\test_drawing_import.py`.

# HBIM Metadata — quản lý metadata HBIM theo 13 nhóm

App desktop (PySide6 + SQLite, một tệp `.hbmeta`). Cấu trúc theo sơ đồ cây và sơ đồ quan hệ (ER) trong
tài liệu "Quy trình HBIM hoàn chỉnh". Không cần đăng nhập. Tên người dùng gõ ở thanh công cụ được ghi vào
cột người tạo/sửa và vào nhật ký thay đổi.

## Chạy

```
run.bat                      (hoặc)   .venv\Scripts\python -m hbim_meta [tệp.hbmeta]
```

Lần đầu, bấm **Dữ liệu mẫu** để tạo `data\metadata\Dinh_lang_Mau.hbmeta`. Đây là đình giả lập, có đủ 13 nhóm
metadata và liên kết N:M.

## Cấu trúc dữ liệu (24 bảng + nhật ký)

| Nhóm | Bảng (↔ = bảng trung gian N:M) |
|---|---|
| 01 Dự án | project (EIR, BEP, tiêu chuẩn) |
| 02 Di tích | site (loại hình, niên đại, xếp hạng, giá trị, nguồn tư liệu) |
| 03 Phân cấp không gian | building → zone → system |
| 04 Cấu kiện | asset (ParentID, LOD/LOI/LOK, ModelStatus, tính nguyên gốc), component_face |
| 05 Khảo sát | survey, ↔ survey_asset |
| 06 Hình học | geometry, ↔ asset_geometry |
| 07 Vật liệu | material, ↔ asset_material |
| 08 Tình trạng | damage (gắn cấu kiện và mặt cấu kiện) |
| 09 Can thiệp | intervention (trước – trong – sau, phê duyệt, nghiệm thu, phiên bản mô hình), ↔ intervention_asset |
| 10 Chứng cứ | evidence (xác minh, độ tin cậy, quyền truy cập), ↔ asset_evidence (gắn được với hư hỏng / can thiệp) |
| 11 Quan hệ | component_relation (đỡ, mộng, tiếp xúc, thuộc về) |
| 12 Tệp số | digital_file (SHA-256, sao lưu, thời hạn lưu trữ), file_version, model_version, ↔ model_link |
| 13 Quản trị | qa_record (kiểm tra, phê duyệt). Mọi bảng có thêm cột người tạo/sửa và thời điểm; change_log lưu dữ liệu trước/sau |

Lược đồ được khai báo dưới dạng dữ liệu trong `schema.py`. Biểu mẫu, sổ đăng ký, QA và xuất/nhập đều sinh
tự động từ đó. Muốn thêm trường thì thêm một dòng `F(...)`.

## Quy ước mã

- Mã phân cấp: `DLM01` → `DLM01-DD` → `DLM01-DD-GG` → `DLM01-DD-GG-KG` → `DLM01-DD-GG-KG-CC-002` → mặt
  `…-CC-002-FA`. Cấu kiện con nối tiếp sau mã cấu kiện cha.
- Bản ghi sự kiện có năm: `DG-2026-001`, `INT-2026-001`, `SUR-2026-001`, `EV-2026-001`, `QA-2026-001`.
- Danh mục: `MAT-001`, `GEO-001`, `FILE-001`.
- Đổi mã một cấu kiện thì mọi bản ghi liên quan đổi theo (ON UPDATE CASCADE).
- Xoá bản ghi: app báo trước số bản ghi sẽ bị xoá dây chuyền.

## Chức năng

- **Phân cấp không gian**: cây Dự án › Di tích › Công trình › Khu vực › Hệ › Cấu kiện (lồng nhau) › Mặt.
  Cấu kiện có hư hỏng nặng được đánh dấu ⚠.
- **Hồ sơ**: thông tin bản ghi, độ đầy đủ thông tin của cấu kiện, và mọi phần liên kết (khảo sát, hình học,
  vật liệu, hư hỏng, can thiệp, chứng cứ, quan hệ, phiên bản BIM, QA, lịch sử). Ở mỗi phần có thể thêm mới,
  liên kết bản ghi có sẵn, mở, sửa hoặc gỡ.
- **Sơ đồ liên kết**: chuỗi phân cấp ở trên, các nhóm liên kết ở hai bên. Bấm vào một nút để đi tới bản ghi đó.
- **Sổ đăng ký**: bảng đầy đủ của từng loại, lọc, sắp xếp, xuất/nhập CSV (mở bằng Excel).
- **Tìm kiếm** không cần dấu trên mọi trường.
- **Kiểm tra QA/QC**:
  - khoá ngoại, trường bắt buộc, danh mục, quy ước mã;
  - độ đầy đủ của cấu kiện;
  - hư hỏng nặng chưa xử lý;
  - can thiệp thiếu phê duyệt hoặc thiếu chứng cứ trước/sau;
  - tệp mất hoặc sai checksum.
- **Xuất / nhập**:
  - JSON toàn bộ (lưu trữ, gộp lại được);
  - CSV từng sổ;
  - tham số cho Revit (khớp theo `Mark = AssetID`);
  - nhập danh sách phần tử Revit (ElementId, Mark, IfcGuid) vào model_link;
  - hồ sơ cấu kiện dạng HTML/JSON;
  - đăng ký tệp kèm SHA-256;
  - sao lưu CSDL.
- **Revit**: `revit/HBIM_Meta_Sync.py` (nút Python Script trong Dynamo) ghi tham số `HBIM_*` vào phần tử
  có Mark trùng AssetID và xuất danh sách phần tử để nhập ngược. *Chưa chạy thử trong Revit.*

## Nhập bản vẽ 2D → HBIM cơ bản (Ctrl+I)

Nút **📐 Nhập bản vẽ → HBIM** đọc bản vẽ, đưa ra tham số để người dùng kiểm tra, rồi tự tạo HBIM.

**Nhiều bản vẽ cho một công trình:**
- Bấm **＋ Thêm bản vẽ…** và chọn nhiều tệp cùng lúc (giữ Ctrl). Có thể bấm thêm nhiều lần.
  PDF nhiều trang được tách thành mỗi trang một dòng.
- Mỗi dòng chỉnh được hai thứ:
  - **Tỉ lệ**: với PDF hoặc ảnh scan;
  - **Vai trò**: Tự nhận / Mặt bằng / Mặt cắt / Mặt đứng / Bỏ qua.
- **Phân tích tất cả** đọc mọi bản vẽ, rồi gộp:
  - lưới cột lấy từ mặt bằng nhận được nhiều cột nhất;
  - cao độ gộp từ mọi bản vẽ (mặt cắt, mặt đứng, ghi chú trên mặt bằng).
- Bấm một dòng để xem trước bản vẽ đó.
- Khi tạo HBIM:
  - mỗi bản vẽ được lưu thành một chứng cứ riêng, ví dụ "Mặt cắt: tên tệp — trang 2";
  - mọi cấu kiện được gắn với tất cả các chứng cứ đó.

**Hồ sơ lớn (hàng trăm trang):**
- Việc phân tích chạy nền, có thanh tiến độ và nút **Dừng**; giao diện không bị treo.
- Các trang được đọc song song trên tối đa 8 nhân CPU.
- Kết quả từng trang được lưu đệm trong `%LOCALAPPDATA%\HBIM_Meta\cache_ban_ve`. Khi phân tích lại (thêm
  tệp, đổi vai trò) app không phải đọc lại; sửa tệp hay đổi tỉ lệ thì trang đó được đọc lại.
- Trang chỉ có chữ (bìa, thuyết minh) và trang chi tiết dày nét được đọc dạng vector. Chỉ trang có ảnh
  phủ phần lớn diện tích mới xử lý như bản scan.
- Trang ghi "CHI TIẾT" được nhận là *Chi tiết*: không dùng làm mặt bằng, cao độ trên đó không tính.
- Khi có nhiều trang trông như mặt bằng, app ưu tiên:
  1. trang có tiêu đề "MẶT BẰNG";
  2. sau đó tới lưới cột đầy đủ, đều đặn, cột cùng hàng cùng đường kính.
- Đo trên máy này: 2 tệp PDF × 101 trang (202 trang) phân tích trong khoảng 4 giây; lần sau lấy từ
  bộ nhớ đệm khoảng 1 giây.
- Chứng cứ khi tạo HBIM:
  - Chỉ những trang thực sự dùng để dựng (trang cho lưới cột, các trang cho cao độ) được gắn với cấu
    kiện. Các trang này gom theo tệp và vai trò, ví dụ "Mặt cắt: hồ sơ.pdf — trang 7–20".
  - Các trang còn lại của mỗi tệp được gom thành một chứng cứ "Hồ sơ bản vẽ (tham khảo)", không gắn
    với từng cấu kiện.
  - Tạo HBIM từ 202 trang mất dưới 1 giây.

Quy trình xử lý:

1. **Đọc** các định dạng:
   - DXF (ezdxf).
   - DWG: chuyển qua ODA File Converter, đã có trên máy.
   - PDF vector (PyMuPDF): đọc nét vẽ, đường tròn, chữ.
   - PDF scan / ảnh PNG, JPG, TIF (OpenCV): nhận vòng tròn, sau đó dò lại tại từng giao điểm trục.
     Với dạng này cần nhập tỉ lệ, và app không đọc được chữ.
2. **Phân tích**:
   - Tỉ lệ / đơn vị lấy từ `$INSUNITS`, từ chữ "TL 1:100" trên bản vẽ, hoặc suy từ các con số kích thước.
   - Lưới cột: nhận cột tròn hoặc vuông; vòng tròn đồng tâm bên ngoài được coi là đá tảng.
   - Loại cột theo hàng (cái / quân / hiên), đường kính cột, khoảng gian, khoảng hàng cột, số chái.
   - Cao độ đọc từ ký hiệu dạng `±0.000`, `+5.300`, gán cho nền, đầu cột từng loại và nóc.
3. **Kiểm tra / sửa** tham số: ô xanh là giá trị đọc được từ bản vẽ, ô cam là giá trị suy đoán.
4. **Tạo HBIM** (LOD200, hình học chi tiết):
   - Mọi cấu kiện mái và khung bám theo **một hàm cao độ mái** (`drawing2d/roof.py`), nên không cấu kiện nào
     lơ lửng.
   - Mặt cắt mái là đường thẳng từ nóc xuống diềm. Độ cong chỉ có ở mép và bờ:
     - diềm võng ở giữa, vểnh dần về hai đầu;
     - góc đao hất lên và đua ra.
   - Có chái → **mái bốn phía kiểu đình Bắc Bộ**:
     - đầu hồi tam giác (ván gió) nằm trên vì hồi;
     - bờ giải đi xuống theo mép đầu hồi tới hàng cột quân (khúc nguyủnh), rồi chéo theo đường góc tới mũi đao;
     - nếu bề rộng chái bằng khoảng hàng cột tương ứng, đường góc đi qua cột quân góc và các cột góc ngoài.
   - Hoành chia đều theo từng đoạn nóc → cột cái → cột quân → tàu mái. Số hoành mỗi mái không là bội số của 4.
   - Cấu kiện dựng ra:

     | Phần | Cấu kiện |
     |---|---|
     | Chân cột | chân tảng (khối vuông, vành, mặt tảng); cột "thượng thu hạ thách" |
     | Vì | câu đầu, đầu dư, chồng rường (con chồng + đấu), trụ trốn, thượng lương |
     | Kẻ, bẩy | kẻ ngồi, bẩy hiên, kẻ chái, kẻ góc (mặt trên song song mái); đấu ở đầu cột; guốc dưới hoành |
     | Liên kết | xà thượng, xà dọc, xà nách, xà ngang chái |
     | Mái | hoành, rui (cong theo mái ở góc), tàu mái, lá mái, 3 lớp tàu đao |
     | Lợp | ngói lót; ngói mũi hài (từng hàng ngói, mép mũi hài tròn) |
     | Bờ, trang trí | bờ nóc có réo, con kìm, bờ giải, mũi đao, ván gió |

   - Chiều cao cột suy từ cấu kiện nó đỡ. Nếu chiều cao cột cái lấy từ bản vẽ, app giải ngược ra độ dốc mái.
   - Tham số mái có thể nhập trong hộp thoại: mép mái (diềm), độ đua, độ vểnh đầu đao. Để trống thì app tự tính.
   - IFC: khối thẳng ghi dạng SweptSolid; khối cong và ngói ghi dạng Tessellation (IfcTriangulatedFaceSet).
   - Ghi đủ phân cấp (gian / chái), vật liệu và các quan hệ đỡ, mộng.
   - Lưu bản vẽ gốc làm chứng cứ, kèm SHA-256.
   - Tạo một đợt khảo sát "Số hoá bản vẽ 2D", lưu toàn bộ tham số.
   - Xuất mô hình **IFC4** (Pset_HBIM, Tag = AssetID) và tệp hình học `*.hbim3d.json`.
   - Liên kết AssetID ↔ IfcGuid trong model_link.
   - Ghi nguồn số liệu: phần lấy từ bản vẽ ghi "Bản vẽ" (LOK2); phần dựng theo kiểu thức ghi
     "Suy đoán theo kiểu thức" (LOK1), cần đối chiếu hiện trường.
5. **Mô hình 3D** (tab riêng):
   - Tô màu theo loại cấu kiện, nguồn số liệu, độ đầy đủ thông tin hoặc hư hỏng.
   - Bấm vào cấu kiện để xem thông tin và mở hồ sơ.
   - Chọn cấu kiện trong cây khi đang ở tab 3D thì cấu kiện đó được tô sáng.

Bản vẽ mẫu (giả lập) nằm ở `data\metadata\ban_ve_mau\`; tạo lại bằng `tests\make_sample_drawings.py`.
- Gộp chung một tờ: `Dinh_mau_mat_bang_mat_cat.*`.
- Tách tệp: `Dinh_mau_mat_bang.dxf` + `Dinh_mau_mat_cat.pdf`.
- PDF 2 trang: `Dinh_mau_2_trang.pdf`.

Giới hạn:
- Cần mặt bằng có vẽ cột. Nếu không đọc được lưới cột, vẫn nhập tay tham số được.
- Chưa tự nhận vì kèo hay hình mái từ mặt cắt / mặt bằng mái dạng scan. App chỉ đọc cao độ (nếu có chữ) và lưới
  cột. Mép mái, độ đua, số chái lấy từ bản vẽ thì nhập tay.
- Chưa dựng sinh cột (cột góc cao dần) và độ ngả đầu cột. Réo bờ nóc được dựng trực tiếp trên bờ.
- Chưa dựng chạm khắc, cửa, tường.

## Kiểm thử

```
.venv\Scripts\python tests\test_hbim_meta.py
.venv\Scripts\python tests\test_drawing_import.py
```
