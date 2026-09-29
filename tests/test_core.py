import re

import io

import openpyxl
import pytest

from app.detector import FileKind, detect
from app.fields import analyze_column, suggest_header_row, value_matches
from app.masking import mask_value
from app.pseudonyms import PseudonymStore, normalize_identity
from app.jobs import JobManager
from app.excel_io import BadPassword, load_workbook


def make_xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_encrypted_xlsx(data: bytes, password: str) -> bytes:
    import msoffcrypto
    from msoffcrypto.format.ooxml import OOXMLFile
    buf = io.BytesIO()
    OOXMLFile(io.BytesIO(data)).encrypt(password, buf)
    return buf.getvalue()


# ---------- 판별 ----------

def test_detect_plain_xlsx():
    assert detect(make_xlsx({"S": [["a"], ["b"]]})).kind == FileKind.PLAIN_XLSX

def test_detect_encrypted_xlsx():
    enc = make_encrypted_xlsx(make_xlsx({"S": [["a"], ["b"]]}), "pw1234")
    assert detect(enc, "x.xlsx").kind == FileKind.ENCRYPTED_XLSX

def test_detect_text_renamed():
    assert detect(b"hello world this is text", "fake.xlsx").kind == FileKind.NOT_EXCEL

def test_detect_empty():
    assert detect(b"").kind == FileKind.CORRUPT

# ---------- 판별식 ----------

def test_value_matchers():
    assert value_matches("email", "a@b.com")
    assert not value_matches("email", "문의: a@b.com")
    assert value_matches("phone", "010-1234-5678")
    assert value_matches("phone", "02 123 4567")
    assert not value_matches("phone", "12345")
    assert value_matches("name", "홍길동")
    assert value_matches("address", "서울특별시 강남구 역삼로 12")

# ---------- 헤더 추정/점수 ----------

def test_suggest_header_row():
    rows = [["보고서", None, None], ["성명", "연락처", "이메일"], ["홍길동", "010-1", "a@b.com"]]
    assert suggest_header_row(rows) == 2

def test_column_scoring_recommend():
    ca = analyze_column(2, "B", "연락처", ["010-1234-5678", "010-9876-5432", "02-555-1234"] * 3)
    assert ca.scores[0].type == "phone" and ca.scores[0].status == "recommend"

def test_column_scoring_header_mismatch():
    ca = analyze_column(1, "A", "주문번호", ["01012345678"] * 10)
    top = ca.scores[0]
    assert top.type == "phone" and top.status == "review"  # 헤더 불일치 → 자동 추천 아님

def test_name_requires_header():
    ca = analyze_column(1, "A", "비고", ["홍길동", "김영희", "이철수"] * 3)
    assert all(s.status != "recommend" for s in ca.scores if s.type == "name")

# ---------- 마스킹 ----------

def test_masking():
    assert mask_value("name", "홍길순") == "홍*순"
    assert mask_value("name", "홍순") == "홍*"
    assert mask_value("company", "가온건설") == "가온***"
    assert mask_value("phone", "010-1234-5678") == "010-****-****"
    assert mask_value("email", "hong@naver.com") == "h***@****.***"
    assert mask_value("address", "서울특별시 강남구 역삼로 12") == "서울특별시 ***"

# ---------- 가명 매핑 ----------

def test_pseudonym_consistency_and_uniqueness():
    st = PseudonymStore(42)
    a1 = st.get("name", " 홍길동 ")
    a2 = st.get("name", "홍길동")
    b = st.get("name", "김영희")
    assert a1 == a2          # 정규화 후 동일 원본 → 동일 가명
    assert a1 != b           # 다른 원본 → 다른 가명

def test_pseudonym_formats():
    st = PseudonymStore(1)
    assert "예시구" in st.get("address", "서울특별시 강남구 역삼로 12")
    assert st.get("email", "A@B.COM") == st.get("email", "a@b.com")
    ph = st.get("phone", "010-1234-5678")
    assert ph.startswith("010-") and ph != "010-1234-5678"
    assert "건설" in st.get("company", "㈜가온건설")   # 업종 접미어 보존

def test_phone_normalize_82():
    assert normalize_identity("phone", "+82-10-1234-5678") == normalize_identity("phone", "010-1234-5678")

# ---------- 통합 변환 ----------

def test_end_to_end_transform():
    data = make_xlsx({
        "고객": [["성명", "연락처", "이메일"], ["홍길동", "010-1234-5678", "a@b.com"], ["김영희", "02-555-1234", "c@d.com"]],
        "주문": [["주문자", "전화"], ["홍길동", "010-1234-5678"], ["박철수", "031-777-8888"]],
    })
    m = JobManager()
    job = m.create()
    e = m.add_file(job, "test.xlsx", data)
    assert e.status == "need_columns"
    sheets = m.analyze(e)
    assert len(sheets) == 2

    m.set_selections(e, {
        "고객": {"header_row": 1, "columns": {"1": "name", "2": "phone", "3": "email"}},
        "주문": {"header_row": 1, "columns": {"1": "name", "2": "phone"}},
    })
    prev = m.preview(e)
    counts = [f["count"] for s in prev["sheets"] for f in s["fields"]]
    assert counts == [2, 2, 2, 2, 2]

    e.status = "ready"
    e.confirmed = True
    m.transform(job)
    assert e.status == "done"

    wb = openpyxl.load_workbook(io.BytesIO(e.result_bytes))
    g, j = wb["고객"], wb["주문"]
    # 시트가 달라도 동일 원본 → 동일 가명
    assert g["A2"].value == j["A2"].value
    assert g["B2"].value == j["B2"].value
    # 다른 원본 → 다른 가명
    assert g["A2"].value != g["A3"].value
    # 헤더는 변하지 않음
    assert g["A1"].value == "성명"

def test_transform_encrypted():
    data = make_xlsx({"S": [["성명"], ["홍길동"]]})
    enc = make_encrypted_xlsx(data, "pw1234")
    m = JobManager()
    job = m.create()
    e = m.add_file(job, "enc.xlsx", enc)
    assert e.status == "need_password"
    assert not m.submit_password(e, "wrong")
    assert e.message == "암호가 맞지 않습니다"
    assert m.submit_password(e, "pw1234")
    assert e.status == "need_columns"

def test_result_name_dedup():
    m = JobManager()
    job = m.create()
    data = make_xlsx({"S": [["이름"], ["홍길동"]]})
    e1 = m.add_file(job, "same.xlsx", data)
    e2 = m.add_file(job, "same.xlsx", data)
    for e in (e1, e2):
        m.set_selections(e, {"S": {"header_row": 1, "columns": {"1": "name"}}})
        e.status = "ready"; e.confirmed = True
    m.transform(job)
    assert e1.result_name != e2.result_name
    z = m.zip_results(job)
    assert z and len(z) > 0


# ---------- 계좌번호·주민번호 ----------

def test_rrn_value_matcher():
    assert value_matches("rrn", "900101-1234567")
    assert value_matches("rrn", "850315-2234567")
    assert not value_matches("rrn", "991301-1234567")   # 월 13 불가
    assert not value_matches("rrn", "12345-123456")

def test_account_value_matcher():
    assert value_matches("account", "110-482-123456")
    assert value_matches("account", "12345678901")
    assert not value_matches("account", "010-1234-5678")  # 전화번호와 구분
    assert not value_matches("account", "12345")

def test_rrn_account_need_header():
    ca = analyze_column(1, "A", "비고", ["900101-1234567"] * 10)
    assert all(s.status != "recommend" for s in ca.scores if s.type == "rrn")
    ca2 = analyze_column(1, "A", "주민등록번호", ["900101-1234567", "850315-2234567"] * 5)
    assert ca2.scores[0].type == "rrn" and ca2.scores[0].status == "recommend"
    ca3 = analyze_column(1, "A", "계좌번호", ["110-482-123456", "3333-12-4567890"] * 5)
    assert ca3.scores[0].type == "account" and ca3.scores[0].status == "recommend"

def test_masking_new_types():
    assert mask_value("rrn", "900101-1234567") == "******-*******"
    assert mask_value("account", "110-482-123456") == "110-***-******"

def test_pseudonym_new_types():
    st = PseudonymStore(7)
    r = st.get("rrn", "900101-1234567")
    assert r != "900101-1234567" and "-" in r and len(r) == 14
    assert st.get("rrn", "900101 1234567") == r          # 정규화 동일성
    a = st.get("account", "110-482-123456")
    b = st.get("account", "3333-12-4567890")
    assert a != b and a.count("-") == 2
    assert all(ch.isdigit() or ch == "-" for ch in a)


# ---------- 금액 ----------

def test_amount_value_matcher():
    assert value_matches("amount", "1,234,000")
    assert value_matches("amount", "15000원")
    assert value_matches("amount", "99.50")
    assert not value_matches("amount", "없음")
    assert not value_matches("amount", "-")

def test_amount_needs_header():
    ca = analyze_column(1, "A", "비고", ["15000", "23000", "9000"] * 4)
    assert all(s.status != "recommend" for s in ca.scores if s.type == "amount")
    ca2 = analyze_column(1, "A", "결제금액", ["1,234,000", "56000", "780원"] * 4)
    assert ca2.scores[0].type == "amount" and ca2.scores[0].status == "recommend"

def test_amount_masking_and_pseudonym():
    assert mask_value("amount", "1,234,000원") == "*,***,***원"
    st = PseudonymStore(3)
    p1 = st.get("amount", "1234567")
    assert p1.isdigit() and len(p1) == 7 and p1 != "1234567"
    assert st.get("amount", "1,234,567") == p1          # 쉼표 정규화 동일성
    p2 = st.get("amount", "12,000원")
    assert p2.endswith("원") and "," in p2               # 텍스트 구조 유지
    p3 = st.get("amount", "99.50")
    assert re.match(r"^\d+\.\d{2}$", p3)                 # 소수점 자릿수 유지

def test_amount_numeric_cell_writes_number():
    import io, openpyxl
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "S"
    ws.append(["품목", "결제금액"]); ws.append(["A", 50000]); ws.append(["B", 12500])
    buf = io.BytesIO(); wb.save(buf)
    m = JobManager(); job = m.create()
    e = m.add_file(job, "amt.xlsx", buf.getvalue())
    m.set_selections(e, {"S": {"header_row": 1, "columns": {"2": "amount"}}})
    e.status = "ready"; e.confirmed = True
    m.transform(job)
    wb2 = openpyxl.load_workbook(io.BytesIO(e.result_bytes))
    assert isinstance(wb2["S"]["B2"].value, int) and wb2["S"]["B2"].value != 50000
