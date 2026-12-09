"""Lược đồ CSDL metadata HBIM — 13 nhóm metadata, ~25 bảng theo sơ đồ ER.

Mỗi bảng được mô tả bằng dữ liệu (không viết SQL tay): giao diện, biểu mẫu, kiểm tra QA,
xuất/nhập đều sinh tự động từ đây. Muốn thêm trường chỉ cần thêm một dòng F(...).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class F:
    name: str                    # tên cột (cũng là khoá trong JSON/CSV)
    label: str                   # nhãn tiếng Việt
    type: str = "text"           # text | longtext | int | real | date | choice | fk | path | bool
    required: bool = False
    fk: str | None = None        # bảng tham chiếu (type="fk")
    choices: tuple = ()
    help: str = ""


@dataclass
class T:
    key: str                     # tên bảng SQL
    label: str                   # tên hiển thị
    group: str                   # nhóm metadata (1 trong 13 nhóm)
    pk: str                      # khoá chính
    prefix: str                  # tiền tố sinh mã tự động
    fields: list[F]
    title: str = ""              # trường dùng làm tên hiển thị
    link: tuple | None = None    # bảng trung gian N:M: (bảng A, cột A, bảng B, cột B)
    hier: str | None = None      # cột cha trong cây phân cấp (dùng cho mã theo cấp)
    gov: bool = True             # có các cột quản trị (người tạo/sửa, thời điểm)

    def f(self, name):
        return next(x for x in self.fields if x.name == name)

    @property
    def cols(self):
        return [x.name for x in self.fields]


GROUPS = ["01. Dự án", "02. Di tích", "03. Phân cấp không gian", "04. Cấu kiện", "05. Khảo sát",
          "06. Hình học", "07. Vật liệu", "08. Tình trạng", "09. Can thiệp", "10. Chứng cứ",
          "11. Quan hệ", "12. Tệp số", "13. Quản trị"]

DATE = "date"
LOD = ("LOD100", "LOD200", "LOD300", "LOD350", "LOD400", "LOD500")
ACCESS = ("Công khai", "Nội bộ", "Hạn chế", "Mật")

COMPONENT_TYPES = (
    "Cột cái", "Cột quân", "Cột hiên", "Cột trốn", "Xà nách", "Xà đai", "Xà thượng", "Xà hạ", "Xà dọc",
    "Câu đầu", "Quá giang", "Kèo", "Kẻ", "Bẩy", "Rường", "Con chồng", "Đấu", "Đầu dư", "Trụ trốn",
    "Thượng lương", "Hoành", "Rui", "Tàu mái", "Ván gió", "Ván nong", "Lá gió", "Cốn", "Y môn",
    "Xà lòng", "Cọc báng", "Ván dong",
    "Cửa bức bàn", "Cửa võng", "Ngưỡng cửa", "Đá tảng", "Bó nền", "Tường hồi", "Tường bao", "Cổ diêm", "Ngói", "Bờ nóc",
    "Đầu đao", "Khác")
SYSTEM_TYPES = ("Hệ khung - vì kèo", "Hệ khung - liên kết dọc", "Hệ mái", "Hệ nền móng",
                "Hệ tường bao", "Hệ cửa - vách", "Hệ trang trí", "Khác")
DAMAGE_TYPES = ("Mối mọt", "Mục", "Nứt", "Tách thớ", "Cong vênh", "Nghiêng", "Lún", "Mất bộ phận",
                "Rêu mốc - thực vật", "Bong tróc sơn thếp", "Ăn mòn", "Hư hỏng liên kết mộng", "Khác")
INTERVENTION_TYPES = ("Bảo quản", "Gia cố", "Chống mối", "Làm sạch", "Bổ sung", "Thay thế",
                      "Tu bổ", "Phục hồi", "Trùng tu", "Di dời", "Khác")


def gov_note():
    return "Tự động: CreatedBy, CreatedAt, ModifiedBy, ModifiedAt"


TABLES: list[T] = [
    # ── 01. DỰ ÁN ────────────────────────────────────────────────────────────────────────────
    T("project", "Dự án", GROUPS[0], "ProjectID", "PRJ", [
        F("ProjectID", "Mã dự án", required=True),
        F("ProjectName", "Tên dự án", required=True),
        F("Objective", "Mục tiêu", "longtext"),
        F("Scope", "Phạm vi", "longtext"),
        F("EIR", "Yêu cầu thông tin (EIR)", "longtext"),
        F("BEP", "Kế hoạch thực hiện BIM (BEP)", "longtext"),
        F("Standards", "Tiêu chuẩn áp dụng"),
        F("Organization", "Đơn vị thực hiện"),
        F("Client", "Chủ đầu tư / đơn vị quản lý"),
        F("StartDate", "Ngày bắt đầu", DATE),
        F("EndDate", "Ngày kết thúc", DATE),
    ], title="ProjectName"),

    # ── 02. DI TÍCH ──────────────────────────────────────────────────────────────────────────
    T("site", "Di tích", GROUPS[1], "SiteID", "DT", [
        F("SiteID", "Mã di tích", required=True),
        F("ProjectID", "Thuộc dự án", "fk", True, fk="project"),
        F("Name", "Tên di tích", required=True),
        F("HeritageType", "Loại hình", "choice", True,
          choices=("Đình", "Chùa", "Đền", "Miếu", "Phủ", "Nhà thờ họ", "Văn miếu", "Nhà ở truyền thống",
                   "Lăng mộ", "Khác")),
        F("Address", "Địa chỉ"),
        F("Province", "Tỉnh / thành"),
        F("Latitude", "Vĩ độ", "real"),
        F("Longitude", "Kinh độ", "real"),
        F("Period", "Niên đại"),
        F("Origin", "Nguồn gốc, lịch sử hình thành", "longtext"),
        F("CulturalValue", "Giá trị văn hoá", "longtext"),
        F("LegalStatus", "Xếp hạng pháp lý", "choice",
          choices=("Di tích quốc gia đặc biệt", "Di tích quốc gia", "Di tích cấp tỉnh",
                   "Trong danh mục kiểm kê", "Chưa xếp hạng")),
        F("RankingDecision", "Quyết định xếp hạng"),
        F("HistoricalSources", "Nguồn tư liệu lịch sử", "longtext"),
    ], title="Name", hier="ProjectID"),

    # ── 03. PHÂN CẤP KHÔNG GIAN ──────────────────────────────────────────────────────────────
    T("building", "Công trình", GROUPS[2], "BuildingID", "CT", [
        F("BuildingID", "Mã công trình", required=True),
        F("SiteID", "Thuộc di tích", "fk", True, fk="site"),
        F("BuildingName", "Tên công trình", required=True),
        F("Function", "Công năng"),
        F("Orientation", "Hướng"),
        F("Bays", "Số gian", "int"),
        F("Wings", "Số chái", "int"),
        F("Period", "Niên đại"),
        F("Description", "Mô tả", "longtext"),
    ], title="BuildingName", hier="SiteID"),
    T("zone", "Khu vực / gian", GROUPS[2], "ZoneID", "KV", [
        F("ZoneID", "Mã khu vực", required=True),
        F("BuildingID", "Thuộc công trình", "fk", True, fk="building"),
        F("ZoneName", "Tên khu vực", required=True),
        F("ZoneType", "Loại", "choice",
          choices=("Gian giữa", "Gian bên", "Gian hồi", "Chái", "Hiên", "Hậu cung", "Tầng mái", "Nền", "Khác")),
        F("Level", "Cao độ / tầng"),
        F("Description", "Mô tả", "longtext"),
    ], title="ZoneName", hier="BuildingID"),
    T("system", "Hệ kết cấu", GROUPS[2], "SystemID", "HT", [
        F("SystemID", "Mã hệ", required=True),
        F("ZoneID", "Thuộc khu vực", "fk", True, fk="zone"),
        F("SystemType", "Loại hệ", "choice", True, choices=SYSTEM_TYPES),
        F("Name", "Tên hệ", required=True),
        F("Description", "Mô tả", "longtext"),
    ], title="Name", hier="ZoneID"),

    # ── 04. CẤU KIỆN ─────────────────────────────────────────────────────────────────────────
    T("asset", "Cấu kiện", GROUPS[3], "AssetID", "CK", [
        F("AssetID", "Mã cấu kiện (AssetID)", required=True,
          help="Khoá trung tâm, đồng bộ với tham số Mark/AssetID trong Revit"),
        F("SystemID", "Thuộc hệ kết cấu", "fk", True, fk="system"),
        F("ParentID", "Cấu kiện cha", "fk", fk="asset"),
        F("ObjectID", "Mã đối tượng (ObjectID)"),
        F("ComponentType", "Loại cấu kiện", "choice", True, choices=COMPONENT_TYPES),
        F("TraditionalName", "Tên truyền thống", required=True),
        F("Location", "Vị trí (trục, gian)"),
        F("Function", "Công năng"),
        F("Orientation", "Hướng"),
        F("Length", "Dài (mm)", "real"),
        F("Width", "Rộng (mm)", "real"),
        F("Height", "Cao (mm)", "real"),
        F("Diameter", "Đường kính (mm)", "real"),
        F("Morphology", "Hình thái", "longtext"),
        F("JointType", "Kiểu liên kết"),
        F("Workmanship", "Phương pháp gia công"),
        F("LOD", "Mức độ chi tiết hình học (LOD)", "choice", choices=LOD),
        F("LOI", "Mức độ thông tin (LOI)", "choice", choices=("LOI1", "LOI2", "LOI3", "LOI4", "LOI5")),
        F("LOK", "Mức độ hiểu biết (LOK)", "choice", choices=("LOK1", "LOK2", "LOK3", "LOK4")),
        F("ModelStatus", "Trạng thái mô hình", "choice", True,
          choices=("Existing", "Restored", "Replaced", "New", "Demolished", "Hypothetical")),
        F("Authenticity", "Tính nguyên gốc", "choice",
          choices=("Nguyên gốc", "Nguyên gốc có sửa chữa", "Thay thế", "Bổ sung mới", "Chưa xác định")),
        F("DataSource", "Nguồn số liệu", "choice",
          choices=("Đo đạc", "Bản vẽ", "Suy đoán theo kiểu thức", "Tư liệu lịch sử", "Phỏng vấn")),
    ], title="TraditionalName", hier="SystemID"),
    T("component_face", "Mặt cấu kiện", GROUPS[3], "FaceID", "FA", [
        F("FaceID", "Mã mặt", required=True),
        F("AssetID", "Thuộc cấu kiện", "fk", True, fk="asset"),
        F("FaceName", "Tên mặt", required=True),
        F("Orientation", "Hướng mặt"),
        F("Description", "Mô tả", "longtext"),
    ], title="FaceName", hier="AssetID"),

    # ── 05. KHẢO SÁT ─────────────────────────────────────────────────────────────────────────
    T("survey", "Đợt khảo sát", GROUPS[4], "SurveyID", "SUR", [
        F("SurveyID", "Mã khảo sát", required=True),
        F("BuildingID", "Công trình khảo sát", "fk", True, fk="building"),
        F("SurveyDate", "Ngày khảo sát", DATE, True),
        F("Method", "Phương pháp", "choice", True,
          choices=("Quét laser mặt đất (TLS)", "Quét laser cầm tay (SLAM)", "Chụp ảnh đo (Photogrammetry)",
                   "UAV / flycam", "Toàn đạc điện tử", "GNSS/RTK", "Đo vẽ thủ công", "Khảo sát hiện trạng",
                   "Thăm dò không phá huỷ", "Số hoá bản vẽ 2D", "Khác")),
        F("Equipment", "Thiết bị"),
        F("Configuration", "Cấu hình thiết bị", "longtext"),
        F("Surveyor", "Người khảo sát", required=True),
        F("Area", "Vùng đo"),
        F("Coverage", "Độ phủ (%)", "real"),
        F("ControlPoints", "Điểm khống chế", "longtext"),
        F("CoordinateSystem", "Hệ toạ độ"),
        F("Accuracy", "Sai số (mm)", "real"),
        F("QAResult", "Kết quả kiểm tra", "longtext"),
    ], title="Method", hier="BuildingID"),
    T("survey_asset", "Khảo sát ↔ cấu kiện", GROUPS[4], "SurveyAssetID", "SA", [
        F("SurveyAssetID", "Mã", required=True),
        F("SurveyID", "Đợt khảo sát", "fk", True, fk="survey"),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("Observation", "Ghi nhận", "longtext"),
    ], link=("survey", "SurveyID", "asset", "AssetID")),

    # ── 06. HÌNH HỌC ─────────────────────────────────────────────────────────────────────────
    T("geometry", "Hình học", GROUPS[5], "GeometryID", "GEO", [
        F("GeometryID", "Mã hình học", required=True),
        F("GeometryType", "Loại", "choice", True,
          choices=("Point cloud", "Mesh", "Surface / NURBS", "Texture / Orthophoto", "BIM geometry",
                   "Bản vẽ 2D", "Khác")),
        F("Description", "Mô tả"),
        F("SurveyID", "Từ đợt khảo sát", "fk", fk="survey"),
        F("FileID", "Tệp số", "fk", fk="digital_file"),
        F("CoordinateSystem", "Hệ toạ độ"),
        F("Transform", "Phép biến đổi (ma trận / offset)", "longtext"),
        F("Accuracy", "Độ chính xác (mm)", "real"),
        F("PointCount", "Số điểm / tam giác", "int"),
        F("Resolution", "Độ phân giải / mật độ"),
    ], title="Description"),
    T("asset_geometry", "Cấu kiện ↔ hình học", GROUPS[5], "AssetGeometryID", "AG", [
        F("AssetGeometryID", "Mã", required=True),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("GeometryID", "Hình học", "fk", True, fk="geometry"),
        F("GeometryRole", "Vai trò", "choice",
          choices=("Dữ liệu đo gốc", "Mô hình hiện trạng", "Mô hình phục dựng", "Tham chiếu", "Khác")),
    ], link=("asset", "AssetID", "geometry", "GeometryID")),

    # ── 07. VẬT LIỆU ─────────────────────────────────────────────────────────────────────────
    T("material", "Vật liệu", GROUPS[6], "MaterialID", "MAT", [
        F("MaterialID", "Mã vật liệu", required=True),
        F("MaterialName", "Tên vật liệu", required=True),
        F("MaterialType", "Nhóm", "choice", True,
          choices=("Gỗ", "Đá", "Gạch", "Ngói", "Vữa", "Đất", "Sơn - thếp", "Kim loại", "Khác")),
        F("Species", "Loài gỗ / chủng loại"),
        F("MaterialOrigin", "Nguồn gốc"),
        F("Properties", "Đặc tính", "longtext"),
        F("SurfaceFinish", "Hoàn thiện bề mặt"),
        F("VerificationSource", "Nguồn xác minh"),
    ], title="MaterialName"),
    T("asset_material", "Cấu kiện ↔ vật liệu", GROUPS[6], "AssetMaterialID", "AM", [
        F("AssetMaterialID", "Mã", required=True),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("MaterialID", "Vật liệu", "fk", True, fk="material"),
        F("Portion", "Bộ phận / tỉ lệ"),
    ], link=("asset", "AssetID", "material", "MaterialID")),

    # ── 08. TÌNH TRẠNG ───────────────────────────────────────────────────────────────────────
    T("damage", "Hư hỏng", GROUPS[7], "DamageID", "DG", [
        F("DamageID", "Mã hư hỏng", required=True),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("FaceID", "Mặt cấu kiện", "fk", fk="component_face"),
        F("DamageType", "Loại hư hỏng", "choice", True, choices=DAMAGE_TYPES),
        F("Location", "Vị trí"),
        F("Extent", "Phạm vi"),
        F("Dimensions", "Kích thước"),
        F("Severity", "Mức độ", "choice", True, choices=("1 - Nhẹ", "2 - Trung bình", "3 - Nặng", "4 - Nguy hiểm")),
        F("Cause", "Nguyên nhân", "longtext"),
        F("ObservationDate", "Ngày ghi nhận", DATE, True),
        F("Assessor", "Người đánh giá"),
        F("Assessment", "Đánh giá", "longtext"),
        F("Monitoring", "Theo dõi", "choice", choices=("Không", "Theo dõi định kỳ", "Theo dõi liên tục", "Đã xử lý")),
    ], title="DamageType"),

    # ── 09. CAN THIỆP ────────────────────────────────────────────────────────────────────────
    T("intervention", "Can thiệp / tu bổ", GROUPS[8], "InterventionID", "INT", [
        F("InterventionID", "Mã can thiệp", required=True),
        F("InterventionType", "Loại can thiệp", "choice", True, choices=INTERVENTION_TYPES),
        F("Title", "Tên công việc", required=True),
        F("StartDate", "Bắt đầu", DATE),
        F("EndDate", "Kết thúc", DATE),
        F("StateBefore", "Hiện trạng trước", "longtext"),
        F("WorkDuring", "Công việc trong quá trình", "longtext"),
        F("StateAfter", "Kết quả sau", "longtext"),
        F("Materials", "Vật liệu sử dụng"),
        F("Technique", "Kỹ thuật"),
        F("Contractor", "Đơn vị thực hiện"),
        F("ApprovalReference", "Văn bản phê duyệt"),
        F("AcceptanceDate", "Ngày nghiệm thu", DATE),
        F("ModelVersionID", "Phiên bản mô hình liên quan", "fk", fk="model_version"),
    ], title="Title"),
    T("intervention_asset", "Can thiệp ↔ cấu kiện", GROUPS[8], "InterventionAssetID", "IA", [
        F("InterventionAssetID", "Mã", required=True),
        F("InterventionID", "Can thiệp", "fk", True, fk="intervention"),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("DamageID", "Xử lý hư hỏng", "fk", fk="damage"),
        F("ActionDescription", "Mô tả hành động", "longtext"),
    ], link=("intervention", "InterventionID", "asset", "AssetID")),

    # ── 10. CHỨNG CỨ ─────────────────────────────────────────────────────────────────────────
    T("evidence", "Chứng cứ / tư liệu", GROUPS[9], "EvidenceID", "EV", [
        F("EvidenceID", "Mã chứng cứ", required=True),
        F("EvidenceType", "Loại", "choice", True,
          choices=("Ảnh", "Bản vẽ", "Point cloud", "Mesh", "Tư liệu lịch sử", "Văn bản pháp lý",
                   "Bia ký - hoành phi", "Phỏng vấn", "Video", "Báo cáo", "Khác")),
        F("Title", "Tiêu đề", required=True),
        F("SourceName", "Nguồn"),
        F("Author", "Tác giả"),
        F("EvidenceDate", "Ngày", DATE),
        F("ReferenceURI", "Đường dẫn / URI"),
        F("FileID", "Tệp số", "fk", fk="digital_file"),
        F("VerificationStatus", "Trạng thái xác minh", "choice", True,
          choices=("Chưa xác minh", "Đã xác minh", "Mâu thuẫn", "Bác bỏ")),
        F("Reliability", "Độ tin cậy", "choice", choices=("Cao", "Trung bình", "Thấp")),
        F("AccessLevel", "Quyền truy cập", "choice", choices=ACCESS),
        F("Description", "Mô tả", "longtext"),
    ], title="Title"),
    T("asset_evidence", "Cấu kiện ↔ chứng cứ", GROUPS[9], "AssetEvidenceID", "AE", [
        F("AssetEvidenceID", "Mã", required=True),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("EvidenceID", "Chứng cứ", "fk", True, fk="evidence"),
        F("EvidenceRole", "Vai trò", "choice",
          choices=("Hiện trạng", "Hư hỏng", "Trước can thiệp", "Trong can thiệp", "Sau can thiệp",
                   "Lịch sử", "Vật liệu", "Nguồn dựng mô hình", "Khác")),
        F("DamageID", "Gắn với hư hỏng", "fk", fk="damage"),
        F("InterventionID", "Gắn với can thiệp", "fk", fk="intervention"),
    ], link=("asset", "AssetID", "evidence", "EvidenceID")),

    # ── 11. QUAN HỆ ──────────────────────────────────────────────────────────────────────────
    T("component_relation", "Quan hệ cấu kiện", GROUPS[10], "RelationID", "REL", [
        F("RelationID", "Mã quan hệ", required=True),
        F("SourceAssetID", "Cấu kiện nguồn", "fk", True, fk="asset"),
        F("TargetAssetID", "Cấu kiện đích", "fk", True, fk="asset"),
        F("RelationType", "Loại quan hệ", "choice", True,
          choices=("Thuộc về", "Liên kết / tiếp xúc", "Đỡ / chịu lực", "Lắp ghép mộng", "Treo / gác lên")),
        F("JointName", "Tên mộng / liên kết"),
        F("Description", "Mô tả", "longtext"),
    ], title="RelationType"),

    # ── 12. TỆP SỐ ───────────────────────────────────────────────────────────────────────────
    T("digital_file", "Tệp số", GROUPS[11], "FileID", "FILE", [
        F("FileID", "Mã tệp", required=True),
        F("FileName", "Tên tệp", required=True),
        F("Format", "Định dạng"),
        F("Category", "Loại dữ liệu", "choice", True, choices=("Original", "Processed", "Derived")),
        F("URI", "Đường dẫn", "path"),
        F("Version", "Phiên bản"),
        F("Checksum", "SHA-256"),
        F("Size", "Dung lượng (byte)", "int"),
        F("Software", "Phần mềm tạo lập"),
        F("Creator", "Người tạo lập"),
        F("AccessLevel", "Quyền truy cập", "choice", choices=ACCESS),
        F("BackupLocation", "Nơi sao lưu"),
        F("RetentionUntil", "Lưu trữ đến", DATE),
    ], title="FileName"),
    T("file_version", "Phiên bản tệp", GROUPS[11], "FileVersionID", "FV", [
        F("FileVersionID", "Mã phiên bản", required=True),
        F("FileID", "Tệp", "fk", True, fk="digital_file"),
        F("Revision", "Lần sửa", required=True),
        F("CreatedDate", "Ngày tạo", DATE),
        F("URI", "Đường dẫn", "path"),
        F("Checksum", "SHA-256"),
        F("Note", "Ghi chú", "longtext"),
    ], title="Revision", hier="FileID"),
    T("model_version", "Phiên bản mô hình", GROUPS[11], "ModelVersionID", "BIM-REV", [
        F("ModelVersionID", "Mã phiên bản", required=True),
        F("Revision", "Lần sửa", required=True),
        F("CreatedDate", "Ngày tạo", DATE),
        F("ModelStatus", "Trạng thái", "choice", choices=("WIP", "Shared", "Published", "Archived")),
        F("Software", "Phần mềm"),
        F("FileID", "Tệp mô hình", "fk", fk="digital_file"),
        F("Description", "Mô tả", "longtext"),
    ], title="Revision"),
    T("model_link", "Cấu kiện ↔ phần tử BIM", GROUPS[11], "ModelLinkID", "ML", [
        F("ModelLinkID", "Mã", required=True),
        F("AssetID", "Cấu kiện", "fk", True, fk="asset"),
        F("ModelVersionID", "Phiên bản mô hình", "fk", True, fk="model_version"),
        F("BIMElementID", "ElementId (Revit)"),
        F("IfcGuid", "IFC GlobalId"),
        F("Mark", "Mark trong Revit"),
    ], link=("asset", "AssetID", "model_version", "ModelVersionID")),

    # ── 13. QUẢN TRỊ ─────────────────────────────────────────────────────────────────────────
    T("qa_record", "Kiểm tra QA/QC", GROUPS[12], "QAID", "QA", [
        F("QAID", "Mã kiểm tra", required=True),
        F("CheckType", "Nội dung kiểm tra", "choice", True,
          choices=("Độ chính xác hình học", "Độ đầy đủ thông tin", "Toàn vẹn tệp", "Đối chiếu hiện trường",
                   "Nghiệm thu mô hình", "Nghiệm thu can thiệp", "Khác")),
        F("FileID", "Tệp được kiểm", "fk", fk="digital_file"),
        F("AssetID", "Cấu kiện được kiểm", "fk", fk="asset"),
        F("Result", "Kết quả", "choice", True, choices=("Đạt", "Đạt có điều kiện", "Không đạt")),
        F("Checker", "Người kiểm tra", required=True),
        F("CheckDate", "Ngày kiểm tra", DATE, True),
        F("Approver", "Người phê duyệt"),
        F("ApprovalStatus", "Phê duyệt", "choice", choices=("Chờ duyệt", "Đã duyệt", "Từ chối")),
        F("Note", "Ghi chú", "longtext"),
    ], title="CheckType"),
]

BY_KEY = {t.key: t for t in TABLES}
GOV_COLS = ["CreatedBy", "CreatedAt", "ModifiedBy", "ModifiedAt"]
GOV_LABELS = {"CreatedBy": "Người tạo", "CreatedAt": "Thời điểm tạo", "ModifiedBy": "Người sửa",
              "ModifiedAt": "Thời điểm sửa"}

# Cây phân cấp không gian: bảng → bảng con
HIERARCHY = ["project", "site", "building", "zone", "system", "asset", "component_face"]


def sql_type(f: F) -> str:
    return {"int": "INTEGER", "real": "REAL", "bool": "INTEGER"}.get(f.type, "TEXT")


def ddl() -> list[str]:
    out = []
    for t in TABLES:
        cols = []
        for f in t.fields:
            c = f'"{f.name}" {sql_type(f)}'
            if f.name == t.pk:
                c += " PRIMARY KEY"
            elif f.required:
                c += " NOT NULL"
            cols.append(c)
        if t.gov:
            cols += [f'"{c}" TEXT' for c in GOV_COLS]
        for f in t.fields:
            if f.type == "fk":
                ref = BY_KEY[f.fk]
                # cha bị xoá → con bị xoá theo nếu là cấp phân cấp / bảng liên kết; ngược lại giữ, đặt NULL
                act = "CASCADE" if (f.required) else "SET NULL"
                cols.append(f'FOREIGN KEY("{f.name}") REFERENCES "{ref.key}"("{ref.pk}") '
                            f'ON DELETE {act} ON UPDATE CASCADE')
        out.append(f'CREATE TABLE IF NOT EXISTS "{t.key}" (\n  ' + ",\n  ".join(cols) + "\n)")
        for f in t.fields:
            if f.type == "fk":
                out.append(f'CREATE INDEX IF NOT EXISTS "ix_{t.key}_{f.name}" ON "{t.key}"("{f.name}")')
    out.append("""CREATE TABLE IF NOT EXISTS change_log (
  LogID INTEGER PRIMARY KEY AUTOINCREMENT,
  At TEXT NOT NULL, User TEXT, TableName TEXT NOT NULL, RecordID TEXT NOT NULL,
  Action TEXT NOT NULL, Before TEXT, After TEXT)""")
    out.append("CREATE INDEX IF NOT EXISTS ix_log_rec ON change_log(TableName, RecordID)")
    out.append("""CREATE TABLE IF NOT EXISTS meta_info (Key TEXT PRIMARY KEY, Value TEXT)""")
    return out
