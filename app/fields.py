"""필드 자동 선별 점수 엔진.

점수: S(c,t) = 0.60 × H(c,t) + 0.40 × V(c,t)
- H: 헤더 일치도 (정확한 별칭 1.0 / 강한 동의어 0.8 / 넓은 단어 0.4 / 불일치 0.0)
- V: 표본 중 값 판별식 통과 비율 (0~1)
- S ≥ 0.80 추천, 0.55~0.80 검토 필요, 미만 추천 없음
- 이름·상호명·주소는 H ≥ 0.8일 때만 자동 추천 (값 오탐 방지)
- 전화번호·이메일은 V ≥ 0.95 & 유효 표본 ≥ 5이면 검토 후보
- 상위 두 유형 점수 차 < 0.15이면 모호함
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# --- 필드 유형 ---------------------------------------------------------------

FIELD_TYPES = ["company", "name", "address", "phone", "email", "rrn", "account", "amount"]

FIELD_LABELS = {
    "company": "상호명",
    "name": "이름",
    "address": "주소",
    "phone": "전화번호",
    "email": "이메일",
    "rrn": "주민번호",
    "account": "계좌번호",
    "amount": "금액",
}

# 헤더 사전: (정확한 별칭 1.0, 강한 동의어 0.8, 넓은 단어 0.4)
HEADER_DICT: dict[str, dict[str, list[str]]] = {
    "company": {
        "exact": ["상호명", "업체명", "회사명", "사업자명", "법인명", "거래처명", "상호", "업체"],
        "strong": ["사업장명", "기업명", "매장명", "점포명", "가맹점", "병원명", "기관명"],
        "broad": ["거래처", "회사", "고객사", "업소"],
    },
    "name": {
        "exact": ["이름", "성명", "고객명", "담당자명", "대표자명", "신청인", "주문자명", "수령인"],
        "strong": ["성함", "담당자", "주문자", "수신인", "회원명", "대표자", "예금주", "입금자"],
        "broad": ["대표", "고객", "수령자"],
    },
    "address": {
        "exact": ["주소", "소재지", "배송지", "사업장주소", "주소지", "도로명주소", "지번주소"],
        "strong": ["배송주소", "배송지주소", "사업장소재지", "거주지", "소재지주소", "회사주소"],
        "broad": ["지역", "위치", "소재"],
    },
    "phone": {
        "exact": ["전화번호", "휴대폰", "연락처", "핸드폰", "휴대전화", "전화", "휴대폰번호", "연락처번호"],
        "strong": ["phone", "mobile", "tel", "hp", "전화번호부", "비상연락처"],
        "broad": ["번호", "연락"],
    },
    "email": {
        "exact": ["이메일", "이메일주소", "메일", "email", "e-mail", "메일주소", "이메일계정"],
        "strong": ["mail", "mailaddress", "전자메일", "전자우편"],
        "broad": ["계정"],
    },
    "rrn": {
        "exact": ["주민등록번호", "주민번호", "주민등록"],
        "strong": ["주민", "생년월일주민번호"],
        "broad": ["생년월일"],
    },
    "account": {
        "exact": ["계좌번호", "입금계좌번호", "은행계좌번호", "계좌"],
        "strong": ["입금계좌", "출금계좌", "정산계좌", "급여계좌"],
        "broad": ["계좌정보", "입금처", "은행"],
    },
    "amount": {
        "exact": ["금액", "총액", "총금액", "결제금액", "청구금액", "입금액", "출금액",
                  "매출액", "공급가액", "부가세", "단가", "합계금액", "정산금액", "견적금액", "거래금액"],
        "strong": ["매출", "비용", "원가", "수수료", "세액", "가격", "대금", "미수금", "잔액", "판매금액"],
        "broad": ["합계", "잔고"],
    },
}

# 헤더가 필수인 필드 (값 형태만으로는 오탐이 쉬움)
HEADER_REQUIRED = {"company", "name", "address", "rrn", "account", "amount"}

RECOMMEND_THRESHOLD = 0.80
REVIEW_THRESHOLD = 0.55
AMBIGUITY_GAP = 0.15
SAMPLE_LIMIT = 100
HEADER_SCAN_ROWS = 10

# --- 값 판별식 (셀 전체가 형식에 맞을 때만 일치) ---------------------------------

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_PHONE_DIGITS_RE = re.compile(r"[\s\-().]+")
_MOBILE_RE = re.compile(r"^(?:\+?82[-\s]?)?01[016789]\d{7,8}$")
_LANDLINE_RE = re.compile(r"^(?:\+?82[-\s]?)?0\d{8,10}$")
_RRN_RE = re.compile(r"^(\d{6})[-\s]?([1-4]\d{6})$")
_ACCOUNT_RE = re.compile(r"^[0-9][0-9\- ]{7,18}[0-9]$")
_AMOUNT_RE = re.compile(r"^[+-]?[\d,]+(\.\d+)?\s*(원|₩|\\)?$")
_KOREAN_NAME_RE = re.compile(r"^[가-힣]{2,5}$")
_WESTERN_NAME_RE = re.compile(r"^[A-Z][a-z]+(?:\s[A-Z][a-z]+){1,2}$")

_COMPANY_SIGNALS = re.compile(
    r"(주식회사|\(주\)|㈜|유한회사|사단법인|재단법인|합자회사|합명회사|"
    r"건설|물산|상사|산업|식품|전자|제약|통신|로지스|유통|마트|백화점|"
    r"병원|의원|약국|학원|교육|은행|증권|보험|카드|캐피탈|호텔|여행사|"
    r"부동산|중개|법무법인|세무|회계|연구소|스튜디오|프린팅|제작소|공업사|상점|식당|카페|미용실)$"
)

_REGIONS = (
    "서울특별시|서울|부산광역시|부산|대구광역시|대구|인천광역시|인천|광주광역시|광주|"
    "대전광역시|대전|울산광역시|울산|세종특별자치시|세종|경기도|경기|강원특별자치도|강원도|강원|"
    "충청북도|충북|충청남도|충남|전라북도|전북|전라남도|전남|경상북도|경북|경상남도|경남|"
    "제주특별자치도|제주도|제주"
)
_ADDRESS_RE = re.compile(
    rf"^({_REGIONS})\s|시\s|군\s|구\s|읍\s|면\s|동\s|로\s*\d|길\s*\d"
)
_ADDRESS_START_RE = re.compile(rf"^({_REGIONS})\b")


def normalize_header(h: str | None) -> str:
    """헤더 비교용 정규화: 소문자, 공백·괄호·기호 제거."""
    if not h:
        return ""
    return re.sub(r"[\s\-_()\[\]{}<>.,'\"#~!@$%^&*+=|:;/\\?]+", "", str(h)).lower()


def header_score(header: str | None, field_type: str) -> float:
    """정규화한 헤더의 필드별 일치도."""
    h = normalize_header(header)
    if not h:
        return 0.0
    d = HEADER_DICT[field_type]
    for level, score in (("exact", 1.0), ("strong", 0.8), ("broad", 0.4)):
        for alias in d[level]:
            a = normalize_header(alias)
            if h == a or (len(a) >= 2 and a in h):
                return score
    return 0.0


def value_matches(field_type: str, text: str) -> bool:
    """셀 전체 값이 필드 형식에 맞는지."""
    t = text.strip()
    if not t:
        return False
    if field_type == "email":
        return bool(_EMAIL_RE.match(t))
    if field_type == "phone":
        digits = _PHONE_DIGITS_RE.sub("", t)
        return bool(_MOBILE_RE.match(digits) or _LANDLINE_RE.match(digits))
    if field_type == "name":
        return bool(_KOREAN_NAME_RE.match(t) or _WESTERN_NAME_RE.match(t))
    if field_type == "company":
        return bool(_COMPANY_SIGNALS.search(t)) or (2 <= len(t) <= 30 and not _ADDRESS_RE.search(t))
    if field_type == "address":
        return bool(_ADDRESS_RE.search(t))
    if field_type == "rrn":
        m = _RRN_RE.match(t)
        if not m:
            return False
        mm, dd = int(m.group(1)[2:4]), int(m.group(1)[4:6])
        return 1 <= mm <= 12 and 1 <= dd <= 31
    if field_type == "account":
        if not _ACCOUNT_RE.match(t):
            return False
        digits = re.sub(r"\D", "", t)
        if not 9 <= len(digits) <= 16:
            return False
        # 전화번호 형식과 겹치면 계좌로는 세지 않음
        return not (_MOBILE_RE.match(digits) or _LANDLINE_RE.match(digits))
    if field_type == "amount":
        if not _AMOUNT_RE.match(t):
            return False
        # 숫자가 1자리 이상이어야 함
        return any(ch.isdigit() for ch in t)
    return False


# --- 헤더 행 추정 ---------------------------------------------------------------

def suggest_header_row(rows_text: list[list[str | None]]) -> int:
    """첫 10행에서 헤더 사전 단어가 가장 많은 행(1-based)을 추천한다."""
    best_row, best_hits = 1, 0
    for i, row in enumerate(rows_text[:HEADER_SCAN_ROWS], start=1):
        hits = 0
        for cell in row:
            if not cell:
                continue
            h = normalize_header(cell)
            if not h or not str(cell).strip():
                continue
            for ftype in FIELD_TYPES:
                if header_score(str(cell), ftype) >= 0.8:
                    hits += 1
                    break
        if hits > best_hits:
            best_row, best_hits = i, hits
    return best_row


# --- 열 분석 ---------------------------------------------------------------------

@dataclass
class FieldScore:
    type: str
    label: str
    score: float
    h: float
    v: float
    status: str       # recommend | review | none
    reason: str


@dataclass
class ColumnAnalysis:
    index: int                 # 1-based column index
    letter: str
    header: str
    nonempty_count: int
    sample_count: int
    scores: list[FieldScore] = field(default_factory=list)
    ambiguous: bool = False


def analyze_column(
    index: int,
    letter: str,
    header: str | None,
    values: list[str],
) -> ColumnAnalysis:
    """한 열에 대한 5개 유형 점수를 계산한다."""
    nonempty = len(values)
    samples = _evenly_sample(values, SAMPLE_LIMIT)
    col = ColumnAnalysis(
        index=index, letter=letter, header=header or "",
        nonempty_count=nonempty, sample_count=len(samples),
    )
    scores: list[FieldScore] = []
    for ftype in FIELD_TYPES:
        h = header_score(header, ftype)
        if samples:
            v = sum(1 for s in samples if value_matches(ftype, s)) / len(samples)
        else:
            v = 0.0
        s = 0.60 * h + 0.40 * v
        status, reason = _classify(ftype, h, v, s, len(samples))
        scores.append(FieldScore(
            type=ftype, label=FIELD_LABELS[ftype], score=round(s, 3),
            h=h, v=round(v, 3), status=status, reason=reason,
        ))
    scores.sort(key=lambda x: x.score, reverse=True)
    # 모호성: 상위 두 유형 점수 차가 작으면 표시
    scored = [s for s in scores if s.status != "none"]
    if len(scored) >= 2 and (scored[0].score - scored[1].score) < AMBIGUITY_GAP:
        col.ambiguous = True
    col.scores = scores
    return col


def _classify(ftype: str, h: float, v: float, s: float, n: int) -> tuple[str, str]:
    h_txt = {1.0: "헤더 일치", 0.8: "헤더 유사", 0.4: "헤더 관련", 0.0: "헤더 불일치"}.get(h, f"헤더 {h}")
    v_txt = f"표본 {round(v * 100)}% 형식 일치" if n else "데이터 없음"
    reason = f"{h_txt}, {v_txt}"
    if s >= RECOMMEND_THRESHOLD:
        if ftype in HEADER_REQUIRED and h < 0.8:
            # 이름·상호명·주소는 헤더 근거 없이 자동 추천하지 않음
            return "review", f"{reason} — 헤더 근거 부족으로 확인 필요"
        return "recommend", reason
    if s >= REVIEW_THRESHOLD:
        return "review", reason
    # 헤더 없이 값만으로 검토 후보 (전화번호·이메일)
    if ftype in ("phone", "email") and v >= 0.95 and n >= 5:
        return "review", f"{v_txt} — 헤더 근거 없이 값 형식만으로 후보"
    return "none", reason


def _evenly_sample(values: list[str], limit: int) -> list[str]:
    """파일 전체에 고르게 분포하도록 최대 limit개 추출."""
    if len(values) <= limit:
        return values
    step = len(values) / limit
    return [values[math.floor(i * step)] for i in range(limit)]
