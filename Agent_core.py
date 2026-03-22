from pydoc import text
import re
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import time
import json
from typing import List, Optional, Dict, Any
from textwrap import dedent
from pydantic import BaseModel, Field, validator
from GUI import ProgramGUI
import tkinter as tk
import logging
from pathlib import Path


# Agno imports
from agno.agent import Agent
from agno.models.ollama import Ollama
from agno.tools.reasoning import ReasoningTools
from agno.tools import Toolkit
from neo4j import GraphDatabase


# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class MonCanCaiThien(BaseModel):
    """Model cho môn học cần cải thiện"""
    ma_mon: str = Field(..., description="Mã số của môn học cần cải thiện")
    ten_mon: str = Field(..., description="Tên đầy đủ của môn học cần cải thiện")
    diem_so: float = Field(..., description="Điểm số hiện tại theo thang điểm GPA (0-10)")
    tin_chi: int = Field(..., description="Số tín chỉ của môn học")
    diem_chu: str = Field(..., description="Điểm chữ hiện tại (A+, A, B+, B, C+, C, D+, D, F)")
    ly_do: str = Field(..., description="Lý do cụ thể tại sao môn này cần cải thiện")
    muc_do_uu_tien: str = Field(..., description="Mức độ ưu tiên: 'Cao', 'Trung bình', 'Thấp'")
    diem_du_kien: Optional[str] = Field(None, description="Điểm chữ dự kiến sau khi học lại (A+, A, B+, B, C+, C, D+, D)")
    @validator('diem_so')
    def validate_diem_so(cls, v):
        if not 0 <= v <= 10:
            raise ValueError('Điểm số phải nằm trong khoảng 0-10')
        return v
    
    @validator('tin_chi')
    def validate_tin_chi(cls, v):
        if v <= 0:
            raise ValueError('Số tín chỉ phải lớn hơn 0')
        return v

class HocPhanUuTien(BaseModel):
    """Model cho học phần được ưu tiên"""
    ma_mon: str = Field(..., description="Mã số của học phần")
    ten_mon: str = Field(..., description="Tên đầy đủ của học phần")
    tin_chi: int = Field(..., description="Số tín chỉ của học phần")
    uu_tien_vi: str = Field(..., description="Lý do ưu tiên học phần này")
    kha_nang_cai_thien: str = Field(..., description="Đánh giá khả năng cải thiện: 'Dễ', 'Trung bình', 'Khó'")
    thoi_gian_de_xuat: str = Field(..., description="Thời gian đề xuất học: 'Học kỳ tới', 'Học kỳ hè', 'Trong năm'")
    diem_du_kien: Optional[str] = Field(None, description="Điểm chữ dự kiến sau khi học lại (A+, A, B+, B, C+, C, D+, D)")

class ChienLuocCaiThien(BaseModel):
    """Model cho chiến lược cải thiện"""
    ten_chien_luoc: str = Field(..., description="Tên chiến lược")
    mo_ta: str = Field(..., description="Mô tả chi tiết chiến lược")
    thoi_gian_thuc_hien: str = Field(..., description="Thời gian thực hiện ước tính")
    do_kho: str = Field(..., description="Mức độ khó: 'Dễ', 'Trung bình', 'Khó'")
    tai_nguyen_can_thiet: List[str] = Field(..., description="Danh sách tài nguyên cần thiết")

class KeHoachHocTap(BaseModel):
    """Model cho kế hoạch học tập"""
    muc_tieu_gpa: float = Field(..., description="Mục tiêu GPA muốn đạt được")
    thoi_gian_du_kien: str = Field(..., description="Thời gian dự kiến để đạt mục tiêu")
    chien_luoc_chinh: List[ChienLuocCaiThien] = Field(..., description="Các chiến lược chính")
    cac_buoc_thuc_hien: List[str] = Field(..., description="Các bước thực hiện cụ thể theo thứ tự")
    rui_ro_tiem_an: List[str] = Field(..., description="Các rủi ro tiềm ẩn và cách phòng tránh")

class PhanTichKetQua(BaseModel):
    """Model chính cho kết quả phân tích"""
    gpa_hien_tai: float = Field(..., description="GPA hiện tại của sinh viên")
    tong_tin_chi_da_hoc: int = Field(..., description="Tổng số tín chỉ đã học")
    tin_chi_can_ra_truong: int = Field(..., description="Tổng số tín chỉ cần để ra trường")
    nhan_xet_tong_quan: str = Field(..., description="Nhận xét chi tiết về tình hình học tập")
    diem_manh: List[str] = Field(..., description="Các điểm mạnh trong học tập")
    diem_yeu: List[str] = Field(..., description="Các điểm yếu cần cải thiện")
    mon_can_cai_thien: List[MonCanCaiThien] = Field(..., description="Danh sách môn học cần cải thiện")
    hoc_phan_uu_tien: List[HocPhanUuTien] = Field(..., description="Danh sách học phần ưu tiên")
    ke_hoach_chi_tiet: KeHoachHocTap = Field(..., description="Kế hoạch học tập chi tiết")
    du_bao_ket_qua: str = Field(..., description="Dự báo khả năng đạt được mục tiêu")

class CalculateGpaTool(Toolkit):
    """Tool để tính toán GPA dựa trên danh sách môn học"""
    def __init__(self):
        super().__init__(name="calculate_gpa_impact")

    def execute(self, mon_hoc: List[Dict[str, Any]], ma_mon_thay_doi: str = None, diem_du_kien: str = None) -> Dict[str, float]:
        """
        Tính toán GPA với điểm mới
        Args:
            mon_hoc: List các môn học với cấu trúc dict
            ma_mon_thay_doi: Mã môn cần thay đổi điểm (string)
            diem_du_kien: Điểm chữ dự kiến (string)
        """
        diem_chu_map = {
            "A+": 4.0, "A": 4.0, "B+": 3.5, "B": 3.0,
            "C+": 2.5, "C": 2.0, "D+": 1.5, "D": 1.0, "F": 0.0
        }

        def tinh_gpa(ds: List[Dict[str, Any]]) -> float:
            tong_diem, tong_tin_chi = 0.0, 0
            for m in ds:
                # Kiểm tra xem m có phải là dict không
                if not isinstance(m, dict):
                    continue
                    
                diem = m.get("diem_chu", "").strip()
                tin_chi = m.get("tin_chi", 0)
                
                # Bỏ qua môn có điểm "--" hoặc không hợp lệ
                if diem == "--" or diem not in diem_chu_map or tin_chi == 0:
                    continue
                    
                tong_diem += diem_chu_map[diem] * tin_chi
                tong_tin_chi += tin_chi
            return round(tong_diem / tong_tin_chi, 4) if tong_tin_chi > 0 else 0.0

        # GPA gốc
        gpa_cu = tinh_gpa(mon_hoc)

        # Nếu không có thay đổi, trả về GPA hiện tại
        if not ma_mon_thay_doi or not diem_du_kien:
            return {"gpa_cu": gpa_cu, "gpa_moi": gpa_cu}

        # Tạo bản sao và thay điểm
        mon_moi = []
        for m in mon_hoc:
            if not isinstance(m, dict):
                continue
                
            m_copy = m.copy()
            if m.get("ma_mon_hoc") == ma_mon_thay_doi:
                m_copy["diem_chu"] = diem_du_kien
            mon_moi.append(m_copy)

        gpa_moi = tinh_gpa(mon_moi)
        return {
            "gpa_cu": gpa_cu,
            "gpa_moi": gpa_moi,
        }
    
    def calculate_all_improvements(self, mon_hoc: List[Dict[str, Any]], improvements: List[HocPhanUuTien]) -> float:
        """Tính GPA sau khi cải thiện tất cả các môn"""
        if not isinstance(mon_hoc, list):
            return 0.0
        
        
        mon_moi = []
        
        for m in mon_hoc:
            if not isinstance(m, dict):
                continue
                
            m_copy = m.copy()
            # Tìm xem môn này có trong danh sách cải thiện không
            for improvement in improvements:
                if (hasattr(improvement, 'ma_mon') and 
                    m.get("ma_mon_hoc") == improvement.ma_mon and 
                    hasattr(improvement, 'diem_du_kien') and 
                    improvement.diem_du_kien):
                    m_copy["diem_chu"] = improvement.diem_du_kien
                    break
            mon_moi.append(m_copy)
        
        return self.execute(mon_moi)["gpa_cu"]

class CalculateImprovementCostTool(Toolkit):
    """Tool để tính tổng số tiền học cho các môn cần cải thiện"""
    def __init__(self):
        super().__init__(
            name="calculate_improvement_cost",
        )
    
    def execute(self, mon_can_cai_thien: List[HocPhanUuTien], cost_per_credit: float) -> float:
        """Tính tổng số tiền học cho các môn cần cải thiện"""
        if not mon_can_cai_thien:
            logger.error("Danh sách môn cần cải thiện rỗng")
            raise ValueError("Danh sách môn cần cải thiện rỗng")
        if cost_per_credit < 0:
            logger.error("Học phí mỗi tín chỉ âm")
            raise ValueError("Học phí mỗi tín chỉ phải không âm")
        total_credits = 0
        for mon in mon_can_cai_thien:
            if mon.tin_chi > 0:
                logger.info(f"Thêm môn {mon.ma_mon} ({mon.tin_chi} tín chỉ) vào tính toán")
                total_credits += mon.tin_chi
        total_cost = round(total_credits * cost_per_credit, 2)
        logger.info(f"Tổng chi phí: {total_cost} VND cho {total_credits} tín chỉ")
        return total_cost

class GpaAnalyzer:
    """Class chính để phân tích GPA"""
    def __init__(self, output_file: str = "ket_qua.json", output_path: str = "ket_qua_khong_dau.json",
             pdf_file_path: str = None, cost_per_credit: float = 0.0, semesters: int = 0,
             neo4j_uri: str = "bolt://localhost:7687", neo4j_user: str = "neo4j", neo4j_password: str = "12345678"):
        self.pdf_file_path = pdf_file_path
        self.output_file = output_file
        self.output_path = output_path
        self.cost_per_credit = cost_per_credit
        self.semesters = semesters
        self.driver = None
        self.knowledge_base = None
        self.agent = None
        self.vector_db = None
        self.knowledge_base_1 = None
        self.knowledge_base_2 = None
        self.knowledge_tools = None
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        
    def setup_driver(self):
        """Thiết lập webdriver với error handling"""
        try:
            options = webdriver.ChromeOptions()
            options.add_argument('--disable-blink-features=AutomationControlled')
            options.add_experimental_option("excludeSwitches", ["enable-automation"])
            options.add_experimental_option('useAutomationExtension', False)
            self.driver = webdriver.Chrome(options=options)
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            logger.info("Webdriver đã được thiết lập thành công")
        except Exception as e:
            logger.error(f"Lỗi khi thiết lập webdriver: {e}")
            raise
    
    def login_and_scrape(self, username: str, password: str) -> Dict[str, Any]:
        """Đăng nhập và scrape dữ liệu với error handling"""
        try:
            self.driver.get("https://sso.hcmut.edu.vn/cas/login?service=https%3A%2F%2Fmybk.hcmut.edu.vn%2Fapp%2Flogin%2Fcas")
            username_field = WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.NAME, "username"))
            )
            username_field.send_keys(username)
            password_field = self.driver.find_element(By.NAME, "password")
            password_field.send_keys(password)
            login_button = self.driver.find_element(By.NAME, 'submit')
            login_button.click()
            self.driver.get("https://mybk.hcmut.edu.vn/app/sinh-vien/ket-qua-hoc-tap/chuong-trinh-dao-tao")
            time.sleep(10)
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.ID, "tab_1"))
            )
            return self._extract_grades_data()
        except TimeoutException:
            logger.error("Timeout khi tải trang")
            raise
        except NoSuchElementException as e:
            logger.error(f"Không tìm thấy element: {e}")
            raise
        except Exception as e:
            logger.error(f"Lỗi trong quá trình đăng nhập và scrape: {e}")
            raise
    
    def _extract_grades_data(self: Any) -> Dict[str, Any]:
        """Trích xuất dữ liệu môn học và thông tin chương trình đào tạo"""
        try:
            # Thông tin sinh viên
            element_1 = self.driver.find_element(By.XPATH, "//div[@id='printPage']/div[1]")
            bang_diem_text = element_1.text
            lines = bang_diem_text.splitlines()

            # Thông tin chương trình đào tạo
            try:
                element_2 = self.driver.find_element(By.XPATH, "//body/div/div/section/div/div/div/div/div[@id='printPage']/div[3]")
                bang_diem_text_1 = element_2.text
                lines_1 = bang_diem_text_1.splitlines()
            except Exception as e:
                logger.warning(f"Lỗi khi lấy thông tin chương trình đào tạo: {e}")
                lines_1 = []

            # Trích xuất môn học theo nhóm
            table = self.driver.find_element(By.ID, "tab_1")
            rows = table.find_elements(By.XPATH, ".//tbody/tr")
            bang_diem = []

            for row in rows:
                cols = row.find_elements(By.TAG_NAME, "td")
                
                if len(cols) >= 6:
                    try:
                        diem_so_raw = cols[3].text.strip()
                        tin_chi = int(cols[5].text.strip()) if cols[5].text.strip().isdigit() else 0
                        diem_so = self._parse_float(diem_so_raw)
                        
                        
                        ma_mon_hoc_raw = cols[1].text.strip()
                        if (ma_mon_hoc_raw == "ENG_GC_600" or ma_mon_hoc_raw == "SA4001" or ma_mon_hoc_raw == "MI1003" or ma_mon_hoc_raw == "CCGDTC") or ma_mon_hoc_raw.startswith("LA"):
                            ma_mon_hoc_raw = None
                            continue
                            
                        mon_hoc = {
                            
                            "ma_mon_hoc": cols[1].text.strip(),
                            "ten_mon_hoc": cols[2].text.strip(),
                            "diem_so": diem_so,
                            "diem_chu": cols[4].text.strip(),
                            "tin_chi": tin_chi,
                        }
                        bang_diem.append(mon_hoc)
                        mon_duoi_7 = [mon for mon in bang_diem if mon["diem_chu"] is not None and mon["diem_chu"] == "C" or mon["diem_chu"] == "D" or mon["diem_chu"] == "D+" or mon["diem_chu"] == "F"]
                        mon_tu_7 = [mon for mon in bang_diem if mon["diem_chu"] is not None and mon["diem_chu"] =="B" or mon["diem_chu"] == "B+" or mon["diem_chu"] == "A" or mon["diem_chu"] == "A+" or mon["diem_chu"] == "C+"]
                        mon_can_hoc= [mon for mon in bang_diem if mon["diem_chu"] == "--"]
                    except Exception as e:
                        logger.warning(f"Lỗi khi xử lý dòng môn học: {e}. Dòng: {[col.text for col in cols]}")
                        continue

            

            return {
                "thong_tin_sinh_vien": lines,
                "chuong_trinh_dao_tao": lines_1,
                "mon_hoc_theo_nhom": {
                    "duoi_C": mon_duoi_7,
                    "tu_C+": mon_tu_7,
                    "mon_can_hoc": mon_can_hoc
                },
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
            }

        except Exception as e:
            logger.error(f"Lỗi khi trích xuất dữ liệu môn học: {e}")
            raise
    
    def _parse_float(self, value: str) -> float:
        """Parse float value an toàn"""
        try:
            if value == "--":
                return 0.0
            return float(value.replace(',', '.'))
        except (ValueError, AttributeError):
            return 0.0
    
    def save_data(self, data: Dict[str, Any]):
        """Lưu dữ liệu vào file JSON"""
        try:
            with open(self.output_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            logger.info(f"Dữ liệu đã được lưu vào {self.output_file}")
        except Exception as e:
            logger.error(f"Lỗi khi lưu dữ liệu: {e}")
            raise
    def xoa_du_lieu_neo4j(self):
        
        try:
            driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.neo4j_user, self.neo4j_password))

            def xoa_tat_ca_du_lieu(tx):
                # Xóa tất cả các nodes và relationships
                tx.run("MATCH (n) DETACH DELETE n")

            with driver.session() as session:
                session.write_transaction(xoa_tat_ca_du_lieu)
        except Exception as e:
            logger.error(f"Lỗi khi xóa dữ liệu Neo4j: {e}")
            raise
    def import_knowledge_to_neo4j(self):
        try:
            logger.info("Bắt đầu import dữ liệu vào Neo4j")
            self.xoa_du_lieu_neo4j()
            with open(self.output_file, encoding="utf-8") as f:
                data = json.load(f)

            # Tách thông tin sinh viên
            ten_sinh_vien = ""
            ma_sinh_vien = ""
            nganh_hoc = ""
            so_tin_chi_tich_luy = 0
            tong_so_tin_chi = 0
            gpa_he_4 = 0.0

            for item in data.get("chuong_trinh_dao_tao", []):
                if item.startswith("Họ và tên:"):
                    ten_sinh_vien = item.split(":", 1)[1].strip()
                if item.startswith("Mã sinh viên:"):
                    ma_sinh_vien = item.split(":", 1)[1].strip()
                if item.startswith("Số tín chỉ tích lũy:"):
                    parts = item.split(":", 1)[1].strip().split("/")
                    so_tin_chi_tich_luy = int(parts[0])
                    tong_so_tin_chi = int(parts[1])
                if item.startswith("Điểm TBTL hệ 4:"):
                    gpa_he_4 = float(item.split(":")[1].split("/")[0].strip())

            for item in data.get("thong_tin_sinh_vien", []):
                if item.startswith("Ngành:"):
                    nganh_hoc = item.split(":", 1)[1].strip()

            driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.neo4j_user, self.neo4j_password))

            def tao_sinh_vien(tx, ma_sinh_vien, ten_sinh_vien, nganh_hoc, so_tin_chi_tich_luy, tong_so_tin_chi, gpa_he_4):
                tx.run(
                    "MERGE (sv:SinhVien {ma: $ma}) "
                    "SET sv.ten = $ten, "
                    "    sv.so_tin_chi_tich_luy = $so_tin_chi_tich_luy, "
                    "    sv.tong_so_tin_chi_can_hoc = $tong_so_tin_chi, "
                    "    sv.gpa_he_4 = $gpa_he_4 "
                    "MERGE (nh:NganhHoc {ten: $nganh}) "
                    "MERGE (sv)-[:THUOC_NGANH]->(nh)",
                    ma=ma_sinh_vien,
                    ten=ten_sinh_vien,
                    so_tin_chi_tich_luy=so_tin_chi_tich_luy,
                    tong_so_tin_chi=tong_so_tin_chi,
                    gpa_he_4=gpa_he_4,
                    nganh=nganh_hoc
                )

            def tao_nhom(tx, ten_nhom):
                tx.run("MERGE (n:Nhom {ten: $ten_nhom})", ten_nhom=ten_nhom)

            def tao_mon_hoc(tx, ma_mon, ten_mon, tin_chi, nhom):
                tx.run(
                    "MERGE (mh:MonHoc {ma: $ma_mon}) "
                    "SET mh.ten = $ten_mon, mh.tin_chi = $tin_chi "
                    "MERGE (n:Nhom {ten: $nhom}) "
                    "MERGE (mh)-[:THUOC_NHOM]->(n)",
                    ma_mon=ma_mon, ten_mon=ten_mon, tin_chi=tin_chi, nhom=nhom
                )

            def sinh_vien_hoc_mon(tx, ma_sinh_vien, ma_mon, diem_so, diem_chu, nhom):
                tx.run(
                    "MATCH (sv:SinhVien {ma: $ma_sinh_vien}), (mh:MonHoc {ma: $ma_mon}) "
                    "MERGE (sv)-[qh:DA_HOC]->(mh) "
                    "SET qh.diem_so = $diem_so, qh.diem_chu = $diem_chu, qh.nhom = $nhom",
                    ma_sinh_vien=ma_sinh_vien, ma_mon=ma_mon, diem_so=diem_so, diem_chu=diem_chu, nhom=nhom
                )

            def sinh_vien_nen_hoc_mon(tx, ma_sinh_vien, ma_mon):
                tx.run(
                    "MATCH (sv:SinhVien {ma: $ma_sinh_vien}), (mh:MonHoc {ma: $ma_mon}) "
                    "MERGE (sv)-[:NEN_HOC]->(mh)",
                    ma_sinh_vien=ma_sinh_vien, ma_mon=ma_mon
                )

            with driver.session() as session:
                session.write_transaction(
                    tao_sinh_vien,
                    ma_sinh_vien,
                    ten_sinh_vien,
                    nganh_hoc,
                    so_tin_chi_tich_luy,
                    tong_so_tin_chi,
                    gpa_he_4
                )

                for nhom in ["duoi_C", "tu_C+", "mon_can_hoc"]:
                    session.write_transaction(tao_nhom, nhom)

                for nhom in ["duoi_C", "tu_C+"]:
                    for mon in data["mon_hoc_theo_nhom"].get(nhom, []):
                        session.write_transaction(
                            tao_mon_hoc,
                            mon['ma_mon_hoc'], mon['ten_mon_hoc'], mon['tin_chi'], nhom
                        )
                        session.write_transaction(
                            sinh_vien_hoc_mon,
                            ma_sinh_vien, mon['ma_mon_hoc'], mon['diem_so'], mon['diem_chu'], nhom
                        )

                for mon in data["mon_hoc_theo_nhom"].get("mon_can_hoc", []):
                    session.write_transaction(
                        tao_mon_hoc,
                        mon['ma_mon_hoc'], mon['ten_mon_hoc'], mon['tin_chi'], "mon_can_hoc"
                    )
                    session.write_transaction(
                        sinh_vien_nen_hoc_mon,
                        ma_sinh_vien, mon['ma_mon_hoc']
                    )

            driver.close()
            logger.info("Đã import dữ liệu vào Neo4j thành công")

        except Exception as e:
            logger.error(f"Lỗi khi import dữ liệu vào Neo4j: {e}")
            raise

    def get_neo4j_data_for_query(self) -> str:
        
        try:
            driver = GraphDatabase.driver(self.neo4j_uri, auth=(self.neo4j_user, self.neo4j_password))
            
            with driver.session() as session:
                # Lấy thông tin sinh viên
                student_info = session.run("""
                    MATCH (sv:SinhVien)-[:THUOC_NGANH]->(nh:NganhHoc)
                    RETURN sv.ma as ma_sinh_vien, sv.ten as ten_sinh_vien, 
                        sv.gpa_he_4 as gpa_hien_tai, sv.so_tin_chi_tich_luy as tin_chi_da_hoc,
                        sv.tong_so_tin_chi_can_hoc as tin_chi_can_ra_truong, nh.ten as nganh_hoc
                """).single()
                # Lấy môn học có điểm dưới C
                mon_duoi_C = session.run("""
                    MATCH (sv:SinhVien)-[rel:DA_HOC]->(mh:MonHoc)-[:THUOC_NHOM]->(:Nhom {ten: "duoi_C"})
                    RETURN mh.ma as ma_mon, mh.ten as ten_mon, mh.tin_chi as tin_chi,
                        rel.diem_so as diem_so, rel.diem_chu as diem_chu
                    ORDER BY rel.diem_so ASC
                """).data()

                # Lấy môn học có điểm từ C+ trở lên
                mon_tu_C_plus = session.run("""
                    MATCH (sv:SinhVien)-[rel:DA_HOC]->(mh:MonHoc)-[:THUOC_NHOM]->(:Nhom {ten: "tu_C+"})
                    RETURN mh.ma as ma_mon, mh.ten as ten_mon, mh.tin_chi as tin_chi,
                        rel.diem_so as diem_so, rel.diem_chu as diem_chu
                    ORDER BY rel.diem_so DESC
                """).data()
                
                # Lấy môn học chưa học (tín chỉ = 0)
                mon_chua_hoc = session.run("""
                    MATCH (sv:SinhVien)-[:NEN_HOC]->(mh:MonHoc)
                    RETURN mh.ma as ma_mon, mh.ten as ten_mon, mh.tin_chi as tin_chi
                """).data()
            
            driver.close()
            
            # Format dữ liệu thành string
            data_string = f"""
            THÔNG TIN SINH VIÊN:
            - Mã sinh viên: {student_info['ma_sinh_vien']}
            - Tên sinh viên: {student_info['ten_sinh_vien']}
            - Ngành học: {student_info['nganh_hoc']}
            - GPA hiện tại (thang 4): {student_info['gpa_hien_tai']}
            - Tín chỉ đã học: {student_info['tin_chi_da_hoc']}
            - Tín chỉ cần để ra trường: {student_info['tin_chi_can_ra_truong']}
            
            CÁC MÔN HỌC CÓ ĐIỂM DƯỚI C+ (CẦN CẢI THIỆN):
            {self._format_mon_hoc_list(mon_duoi_C)}

            CÁC MÔN HỌC CÓ ĐIỂM TỪ C+ TRỞ LÊN (ĐẠT YÊU CẦU):
            {self._format_mon_hoc_list(mon_tu_C_plus)}

            CÁC MÔN HỌC CHƯA HỌC (CÓ THỂ HỌC THÊM):
            {self._format_mon_chua_hoc_list(mon_chua_hoc)}
            """
            
            return data_string
            
        except Exception as e:
            logger.error(f"Lỗi khi lấy dữ liệu từ Neo4j: {e}")
            return "Không thể lấy dữ liệu từ Neo4j"

    def _format_mon_hoc_list(self, mon_list: List[Dict]) -> str:
        """Format danh sách môn học thành string"""
        if not mon_list:
            return "Không có môn nào"
        
        result = []
        for mon in mon_list:
            result.append(f"  - {mon['ma_mon']}: {mon['ten_mon']} ({mon['tin_chi']} TC) - Điểm: {mon['diem_so']} ({mon['diem_chu']})")
        return "\n".join(result)

    def _format_mon_chua_hoc_list(self, mon_list: List[Dict]) -> str:
        """Format danh sách môn chưa học thành string"""
        if not mon_list:
            return "Không có môn nào"
        
        result = []
        for mon in mon_list:
            result.append(f"  - {mon['ma_mon']}: {mon['ten_mon']} ({mon['tin_chi']} TC)")
        return "\n".join(result)        
    def setup_agent(self, data: Dict[str, Any]):
        """Thiết lập agent với cấu hình nâng cao"""
        try:      
            self.agent = Agent(
                name="GPA Analysis Expert",
                role="Chuyên gia phân tích và tư vấn cải thiện GPA",
                model=Ollama(id="qwen3:14b"),
        
                
                tools=[ ReasoningTools(add_instructions=True),CalculateGpaTool(), CalculateImprovementCostTool()],
                description=dedent("""
                    Bạn là chuyên gia phân tích học tập và tư vấn cải thiện GPA hàng đầu.
                    Bạn có khả năng:
                    - Phân tích chính xác kết quả học tập từ dữ liệu thực tế
                    - Đưa ra các đề xuất cải thiện GPA khoa học và thực tiễn
                    - Tính toán chi phí học lại các môn cần cải thiện
                    - Tạo kế hoạch học tập chi tiết và khả thi
                    - Đánh giá rủi ro và đưa ra lời khuyên phòng ngừa
                """),
                instructions=[
                    dedent(f"""
                    DỮ LIỆU CẦN PHÂN TÍCH:
                    - GPA hiện tại: 
                    - Tổng tín chỉ đã học: 
                    
                    
                    QUY TRÌNH PHÂN TÍCH BẮC BUỘC:
                    1. ĐẦU TIÊN ĐỌC HẾT TẤT CẢ DỮ LIỆU ĐƯỢC CUNG CẤP TỪ USER THÔNG QUA GRAPH MAP
                    2. TÌM KIẾM DỮ LIỆU THEO CÁC THỨ TỰ SAU DÂY:
                           SỐ TÍN CHỈ TÍCH LŨY CỦA SINH VIÊN 
                           ĐIỂM TRUNG BÌNH TĨNH LŨY (THEO THANG ĐIỂM 4) CỦA SINH VIÊN
                           CÁC MÔN HỌC CÓ ĐIỂM TỪ C+ ĐIỂM ĐỔ LÊN 
                           CÁC MÔN HỌC CÓ ĐIỂM DƯỚI C+ ĐIỂM
                           CÁC MÔN HỌC CHƯA HỌC 
                    LƯU Ý: NHỮNG MÔN CHƯA HỌC BẠN CÓ THỂ SUGGEST USER HỌC NHỮNG MÔN NÀY ĐỂ TĂNG TÍN CHỈ, HOẶC ĐỂ TĂNG ĐIỂM GPA
                           KHÔNG ĐƯỢC ĐỀ XUẤT HỌC LẠI MÔN ĐÃ CÓ ĐIỂM >= C+ (CHO DÙ MỨC ĐỘ ƯU TIÊN CAO CŨNG KHÔNG ĐỀ XUẤT) 
                           Chỉ cải thiện đến khi đạt được mục tiêu GPA nếu đủ điều kiện rồi không đề xuất học cải thiện nữa.      
                    3. Phân tích dựa trên điểm số thực tế từ trường "diem_chu"
                       - Diem_chu F = 0.0, D = 1.0, D+=1.5, C = 2.0, C+ = 2.5, B = 3.0, B+ = 3.5, A = 4.0
                    4. Ưu tiên các môn có điểm từ < 4.0 (Grade F) và < 6.0 (Grade D) để cải thiện
                    5. Sử dụng CalculateImprovementCostTool để tính tổng chi phí học lại các môn cần cải thiện
                    6. Trong hoc_phan_uu_tien, cung cấp diem_du_kien (A+, A, B+, B, C+, C, D+, D) cho mỗi môn dựa trên kha_nang_cai_thien
                    7. KHÔNG đề xuất học lại môn đã có điểm >= C+ (CHO DÙ MỨC ĐỘ ƯU TIÊN CAO CŨNG KHÔNG ĐỀ XUẤT)
                    8. Từ Thời gian học kỳ còn lại mà user cung cấp hãy đưa ra kế hoạch học tập chi tiết cho từng môn cần cải thiện.
                    9. Chỉ cải thiện đến khi đạt được mục tiêu GPA nếu đủ điều kiện rồi không đề xuất học cải thiện nữa.
                    """),
                    dedent("""
                    NGUYÊN TẮC PHÂN TÍCH:
                    1. Tính toán chính xác:
                       - Xác định các môn có điểm thấp nhất (< 5.0, < 6.0)
                       - Ưu tiên môn có tín chỉ cao và điểm thấp
                       - Tính toán khả năng cải thiện GPA thực tế
                    2. Đề xuất thực tiễn:
                       - Chỉ đề xuất học lại những môn thật sự cần thiết
                       - Ưu tiên các môn dễ cải thiện điểm số
                       - Xem xét tỷ lệ chi phí/lợi ích của việc học lại
                    3. Kế hoạch khả thi:
                       - Đưa ra timeline cụ thể
                       - Ước tính thời gian cần thiết cho mỗi môn
                       - Cân nhắc khả năng thực hiện của sinh viên
                    4. Điểm dự kiến:
                       - Dựa trên kết quả học tập hiện tại
                       - Đưa ra điểm dự kiến có thể đạt được nếu học lại ít nhất đạt được điểm B trở lên
                       - Đưa ra điểm dự kiến phải đạt được đủ điều kiện để đạt GPA {target_gpa}
                    """),
                    dedent("""
                    CÁCH TÍNH TOÁN GPA MỚI:
                    - Sử dụng CalculateGpaTool để tính toán GPA mới
                    - Khi học lại: thay thế điểm cũ bằng điểm mới (diem_du_kien)
                    - Ước tính điểm có thể đạt được dựa trên thực tế
                    - Chỉ cải thiện đến khi đạt được mục tiêu GPA nếu đủ điều kiện rồi không đề xuất học cải thiện nữa.
                    
                    LƯU Ý QUAN TRỌNG:
                    - Nếu không đọc được tên môn học thì chỉ cần sử dụng mã môn học
                    - KHÔNG đề xuất học lại môn đã có điểm >= C+ (CHO DÙ MỨC ĐỘ ƯU TIÊN CAO CŨNG KHÔNG ĐỀ XUẤT)
                    - Xem xét khả năng tài chính và thời gian của sinh viên
                    """)
                ],
                response_model=PhanTichKetQua,
                #knowledge=self.knowledge_base,
                #search_knowledge=True,
                reasoning=False,
                markdown=True,
                add_references=True,
                show_tool_calls=True,
                add_history_to_messages=True,
                num_history_responses=3,
                structured_outputs=True,
                debug_mode=True
            )
            #self.knowledge_base.load(recreate=True)
            logger.info("Agent đã được thiết lập thành công")
        except Exception as e:
            logger.error(f"Lỗi khi thiết lập agent: {e}")
            raise
    
    def analyze_gpa(self, target_gpa: float = 3.6, cost_per_credit: float = 0.0, semesters: int = 0) -> PhanTichKetQua:
        """Phân tích GPA và đưa ra kế hoạch cải thiện"""
        try:
            neo4j_data = self.get_neo4j_data_for_query()
            query = dedent(f"""
            Hãy phân tích chi tiết kết quả học tập của tôi và đưa ra kế hoạch cải thiện để đạt GPA {target_gpa}.
            DỮ LIỆU TỪ GRAPH DATABASE:
            {neo4j_data}
             YÊU CẦN CỤ THỂ:
        1. Dựa trên dữ liệu graph database ở trên để phân tích
        - Xác định GPA hiện tại và tổng tín chỉ đã học
        - Tín chỉ cần để ra trường
        - Xác định những học phần chưa học
        2. Phân tích tình hình học tập hiện tại một cách khách quan
        3. Xác định chính xác các môn cần cải thiện 
        4. KHÔNG CẢI THIỆN NHỮNG MÔN ĐÃ CÓ ĐIỂM ĐẠT ĐIỂM C+ TRỞ LÊN)
        5. Tính GPA sau khi thay đổi `diem_du_kien` của các môn cần cải thiện
        6. Chỉ cải thiện đến khi đạt được mục tiêu GPA nếu đủ điều kiện rồi không đề xuất học cải thiện nữa.
        7. Nếu GPA vẫn chưa đạt yêu cầu, hãy chọn thêm các môn chưa học và gán `diem_du_kien` phù hợp (ưu tiên A+, A, B+,B)
        8. Khi nào GPA >= {target_gpa}, hãy dừng và báo đạt
        9. Cần gọi công cụ `calculate_gpa` trong quá trình suy luận để biết mình đã đủ hay chưa
        10. Nếu cải thiện vẫn chưa đủ điểm thì hãy đề xuất các học phần chưa học để tăng tín chỉ và GPA
        11. Ưu tiên các môn có tác động lớn nhất đến GPA
        12. Sử dụng CalculateImprovementCostTool để tính tổng chi phí học lại các môn cần cải thiện với học phí {cost_per_credit} VND mỗi tín chỉ
        13. Đưa ra kế hoạch cải thiện thực tế và khả thi, bao gồm chi phí học lại
        14. Cung cấp diem_du_kien (A+, A, B+, B, C+, C, D+, D) cho mỗi môn trong hoc_phan_uu_tien dựa trên kha_nang_cai_thien
        15. Thời gian còn lại để cải thiện GPA là {semesters} học kỳ
        16. Một học kỳ chỉ có thể tối đa 21 tín chỉ.
        17. Đánh giá rủi ro và thời gian cần thiết
        """)
            response = self.agent.run(query)
            if hasattr(response, 'content') and response.content:
                return response.content
            else:
                logger.error("Không nhận được phản hồi từ agent")
                raise ValueError("Agent không trả về kết quả phân tích")
        except Exception as e:
            logger.error(f"Lỗi khi phân tích GPA: {e}")
            raise    
    
    def cleanup(self):
        """Dọn dẹp tài nguyên"""
        if self.driver:
            self.driver.quit()
            logger.info("Webdriver đã được đóng")

def main():
    """Hàm chính"""
    analyzer = None
    try:
        root = tk.Tk()
        app = ProgramGUI(root)
        root.mainloop()
        if not hasattr(app, "data") or not app.data:
            raise ValueError("Không có dữ liệu từ GUI.")
        user_data = app.data
        try:
            target_gpa = user_data.get("training_program", {}).get("gpa", 3.6)
            if not 0 <= target_gpa <= 4.0:
                raise ValueError("GPA phải nằm trong khoảng 0-4.0")
        except ValueError as e:
            print(f"Lỗi: {e}")
            target_gpa = 3.6
        print(f" Mục tiêu GPA: {target_gpa}")
        credit_fee = user_data.get("training_program", {}).get("credit_fee", 0.0)
        print(f" Học phí mỗi tín chỉ: {credit_fee} VND")
        remaining_semesters=user_data.get("training_program", {}).get("remaining_semesters", 0)
        print("\n BƯỚC 3: THU THẬP DỮ LIỆU TỪ MyBK")
        user_info = user_data.get("user_info", {})
        username = user_info.get("username", "")
        password = user_info.get("password", "")
        if not username or not password:
            raise ValueError("Thiếu thông tin đăng nhập MyBK")
        pdf_file_path = user_data.get("training_program", {}).get("pdf_file_path", "")
        analyzer = GpaAnalyzer(
            output_file="ket_qua.json",
            output_path="ket_qua_khong_dau.json",
            pdf_file_path=pdf_file_path,
            cost_per_credit=credit_fee,
            semesters=remaining_semesters)
        
        analyzer.setup_driver()
        print(" Đang scrape dữ liệu môn học...")
 
        scraped_data = analyzer.login_and_scrape(username, password)
        print(" Đang lưu dữ liệu...")
        analyzer.save_data(scraped_data)
        if analyzer.driver:
            analyzer.driver.quit()
            analyzer.driver = None
        analyzer.import_knowledge_to_neo4j()    
        print(" Đã thu thập dữ liệu môn học")
       
        analyzer.setup_agent(scraped_data)
        
        print("Đang phân tích dữ liệu và tạo kế hoạch cải thiện...")
        result = analyzer.analyze_gpa(target_gpa=target_gpa, cost_per_credit=credit_fee, semesters=remaining_semesters)
        print("\n" + "="*50)
        print(" KẾT QUẢ PHÂN TÍCH GPA")
        print("="*50)
        if isinstance(result, PhanTichKetQua):
            print(f" GPA hiện tại: {result.gpa_hien_tai:.2f}")
            print(f" Tổng tín chỉ cần học: {result.tin_chi_can_ra_truong}")
            print(f" Tổng tín chỉ đã học: {result.tong_tin_chi_da_hoc}")
            print(f" Mục tiêu GPA: {target_gpa:.2f}")
            print(f"\n Nhận xét: {result.nhan_xet_tong_quan}")
            print(f"\n Dự báo: {result.du_bao_ket_qua}")
            print(f"\n Các môn cần cải thiện: { result.hoc_phan_uu_tien}")
            total_cost = CalculateImprovementCostTool().execute(result.hoc_phan_uu_tien, credit_fee)
            print(f"\n Tổng chi phí học lại các môn cần cải thiện: {total_cost} VND")
            
            # Tính GPA mới sau khi học lại các môn cần cải thiện
            all_mon_hoc = []
            mon_hoc_data = scraped_data.get("mon_hoc_theo_nhom", {})
            for nhom_name in ["duoi_C", "tu_C+", "mon_can_hoc"]:
                nhom_data = mon_hoc_data.get(nhom_name, [])
                if isinstance(nhom_data, list):
                    all_mon_hoc.extend(nhom_data)
            # Tính GPA mới nếu có dữ liệu môn học
            if all_mon_hoc and result.hoc_phan_uu_tien:
                calc_tool = CalculateGpaTool()
                new_gpa = calc_tool.calculate_all_improvements(all_mon_hoc, result.hoc_phan_uu_tien)
                for imp in result.hoc_phan_uu_tien:
                    if imp.diem_du_kien:
                        print(f" - Môn {imp.ma_mon} ({imp.ten_mon}): Điểm dự kiến {imp.diem_du_kien}")
                print(f"\n GPA dự kiến sau khi cải thiện: {new_gpa:.2f}")
            
                if new_gpa >= target_gpa:
                    print(f" Kết quả: Đạt được mục tiêu GPA {target_gpa:.2f}")
                else:
                    print(f" Kết quả: Chưa đạt mục tiêu GPA {target_gpa:.2f}. Cần thêm nỗ lực hoặc học thêm môn.")
        else:
            print(" Phân tích đã hoàn thành. Vui lòng kiểm tra kết quả chi tiết.")
    except KeyboardInterrupt:
        print("\nChương trình đã bị dừng bởi người dùng")
    except Exception as e:
        logger.error(f"Lỗi trong quá trình thực hiện: {e}")
        print(f" Đã xảy ra lỗi: {e}")
    finally:
        if analyzer:
            analyzer.cleanup()

if __name__ == "__main__":
    main()  