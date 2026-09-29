"""가명 생성기.

작업 묶음 단위로 필드 유형별 (정규화 원본 → 가명) 매핑을 유지한다.
서로 다른 원본이 같은 가명으로 충돌하지 않도록 used 집합을 관리한다.

정책:
- 이름: 실제 형태의 가상 이름 (성 + 두 글자 조합)
- 상호명: 가상 상호 + 법인 접미어·업종 접미어 보존
- 주소: 시·도 보존 + 이하 가상 주소
- 전화번호: 완전 가상 번호 (앞 국번 유지, 이하 가상 숫자)
- 이메일: userNNNN@example.com 예약 도메인
"""
from __future__ import annotations

import itertools
import random
import re


def normalize_identity(field_type: str, text: str) -> str:
    """동일성 판단용 정규화."""
    t = text.strip()
    if field_type == "email":
        return re.sub(r"\s+", "", t).lower()
    if field_type in ("phone", "rrn", "account"):
        d = re.sub(r"\D", "", t)
        if field_type == "phone" and d.startswith("82") and len(d) >= 11:
            d = "0" + d[2:]
        return d
    if field_type == "amount":
        # 쉼표·공백·통화 기호를 제거한 숫자 문자열이 동일성 기준
        return re.sub(r"[\s,₩원\\]", "", t)
    if field_type == "company":
        t = re.sub(r"주식회사|㈜|유한회사|사단법인|재단법인|합자회사|합명회사", "", t)
        return re.sub(r"[\s()㈜]+", "", t).lower()
    if field_type == "name":
        return re.sub(r"\s+", "", t)
    if field_type == "address":
        return re.sub(r"\s+", " ", t)
    return t


_SURNAMES = list("김이박최정강조윤장임한오서신권황안송류홍전고문양손배조백허남심노하곽성차주우구신임나전민유진지엄채원천방공강현")
_SURNAMES = list(dict.fromkeys(_SURNAMES))
_GIVEN = [
    "민준","서연","지우","서준","도윤","시우","주원","하준","지훈","준서","건우","현우","우진","지호","예준",
    "수빈","지민","은서","서윤","채원","지윤","윤서","다은","하은","소율","민서","예은","서아","지아","수아",
    "준혁","재민","승현","성민","태현","동현","영수","정훈","상훈","기훈","보람","가연","나연","다연","라온",
    "시온","이안","로운","하온","도현","준우","연우","태우","진우","선우","건희","윤아","하늘","별하","봄이",
]

_COMPANY_CORES = [
    "나래","가온","한빛","새론","드림","바른","푸른","아름","참좋은","늘픔","두손","마음","하나로","온누리",
    "다함께","이든","미래로","새봄","여울","솔빛","들꽃","늘봄","한울","더함","참된","밝은","정든","고운맘",
    "열린","든든","씩씩한","알찬","속깊은","따뜻한","반듯한","올곧은","매일","굿모닝","해피","스마일","좋은날",
]

_LEGAL_SUFFIX_RE = re.compile(
    r"(주식회사|㈜|유한회사|사단법인|재단법인|합자회사|합명회사|\(주\)|\(유\)|\(재\)|\(사\))"
)
_INDUSTRY_RE = re.compile(
    r"(건설|물산|상사|산업|식품|전자|제약|통신|로지스틱스?|유통|마트|백화점|병원|의원|약국|"
    r"학원|교육|은행|증권|보험|카드|캐피탈|호텔|여행사|부동산|중개|법무법인|세무사?|회계법인?|"
    r"연구소|스튜디오|프린팅|제작소|공업사|정비|상점|식당|분식|카페|미용실|철물점|슈퍼|문구|서점)$"
)
_REGION_RE = re.compile(
    r"^(서울특별시|서울시|서울|부산광역시|부산시|부산|대구광역시|대구시|대구|인천광역시|인천시|인천|"
    r"광주광역시|광주시|광주|대전광역시|대전시|대전|울산광역시|울산시|울산|세종특별자치시|세종시|세종|"
    r"경기도|경기|강원특별자치도|강원도|강원|충청북도|충북|충청남도|충남|전라북도|전북|전라남도|전남|"
    r"경상북도|경북|경상남도|경남|제주특별자치도|제주도|제주)\b"
)
_DIGIT_GROUP_RE = re.compile(r"(\d+|\D+)")


class PseudonymStore:
    """작업 묶음 단위 가명 매핑 저장소."""

    def __init__(self, seed: int):
        self._maps: dict[str, dict[str, str]] = {t: {} for t in
            ("company", "name", "address", "phone", "email", "rrn", "account", "amount")}
        self._used: dict[str, set[str]] = {t: set() for t in self._maps}
        rng = random.Random(seed)
        self._rng = rng
        self._name_pool = [s + g for s, g in itertools.product(_SURNAMES, _GIVEN)]
        rng.shuffle(self._name_pool)
        self._cores = _COMPANY_CORES[:]
        rng.shuffle(self._cores)
        self._counters: dict[str, int] = {}

    def get(self, field_type: str, original: str) -> str:
        """정규화 원본 → 가명. 동일 원본은 동일 가명, 충돌 없음."""
        norm = normalize_identity(field_type, original)
        m = self._maps[field_type]
        if norm in m:
            return m[norm]
        pseudo = self._generate(field_type, original)
        while pseudo in self._used[field_type]:
            pseudo = self._generate(field_type, original)
        m[norm] = pseudo
        self._used[field_type].add(pseudo)
        return pseudo

    def _next(self, key: str) -> int:
        self._counters[key] = self._counters.get(key, 0) + 1
        return self._counters[key]

    def _generate(self, field_type: str, original: str) -> str:
        if field_type == "name":
            if self._name_pool:
                return self._name_pool.pop()
            return f"가명{self._next('name'):05d}"
        if field_type == "company":
            return self._company(original)
        if field_type == "address":
            return self._address(original)
        if field_type == "phone":
            return self._phone(original)
        if field_type == "email":
            return f"user{self._next('email'):04d}@example.com"
        if field_type == "rrn":
            return self._rrn()
        if field_type == "account":
            return self._account(original)
        if field_type == "amount":
            return self._amount(original)
        return "***"

    def _company(self, original: str) -> str:
        core = self._cores[self._next("company") % len(self._cores)]
        legal = _LEGAL_SUFFIX_RE.search(original)
        body = _LEGAL_SUFFIX_RE.sub("", original).strip()
        industry = _INDUSTRY_RE.search(body)
        name = core + (industry.group(1) if industry else "상사")
        if legal:
            s = legal.group(1)
            if s in ("㈜", "(주)"):
                return f"㈜{name}"
            if s in ("(유)",):
                return f"유한회사 {name}"
            if s in ("(재)", "재단법인"):
                return f"재단법인 {name}"
            if s in ("(사)", "사단법인"):
                return f"사단법인 {name}"
            return f"{s} {name}"
        return name

    def _address(self, original: str) -> str:
        n = self._next("address")
        region = _REGION_RE.match(original.strip())
        if region:
            return f"{region.group(1)} 예시구 예시로 {n}"
        return f"예시시 예시구 예시로 {n}"

    def _phone(self, original: str) -> str:
        # 첫 숫자 그룹(국번/지역번호 형태)만 유지하고 나머지를 가상 숫자로 대체
        n = self._next("phone")
        fake = f"{n % 10000:04d}{n // 10000 % 10000:04d}"
        parts = _DIGIT_GROUP_RE.findall(original.strip())
        needed = sum(len(p) for i, p in enumerate(parts) if p.isdigit() and i > 0)
        if needed:
            pool = (fake * 8)[:needed].ljust(needed, "0")
            out, pos, kept = [], 0, False
            for p in parts:
                if p.isdigit():
                    if not kept:
                        out.append(p)   # 첫 그룹은 형태 유지
                        kept = True
                    else:
                        k = len(p)
                        out.append(pool[pos:pos + k])
                        pos += k
                else:
                    out.append(p)
            return "".join(out)
        return f"010-{fake[:4]}-{fake[4:8]}"

    def _rrn(self) -> str:
        # 완전 가상 주민번호: 형식만 유지, 모든 자리 가상 숫자
        n = self._next("rrn")
        birth = f"{40 + n % 60:02d}{1 + (n // 60) % 12:02d}{1 + (n // 720) % 28:02d}"
        return f"{birth}-{1 + n % 4}{n % 1000000:06d}"

    def _account(self, original: str) -> str:
        # 하이픈·그룹 구조만 유지하고 모든 숫자를 가상으로 대체
        n = self._next("account")
        pool = f"{n:012d}" * 4
        parts = _DIGIT_GROUP_RE.findall(original.strip())
        needed = sum(len(p) for p in parts if p.isdigit())
        if not needed:
            return pool[:12]
        out, pos = [], 0
        for p in parts:
            if p.isdigit():
                k = len(p)
                out.append(pool[pos:pos + k])
                pos += k
            else:
                out.append(p)
        return "".join(out)

    def _amount(self, original: str) -> str:
        """원본 자릿수·소수점 자릿수를 유지한 임의 숫자.

        숫자 셀에는 숫자로, `12,000원` 같은 텍스트에는 구조를 유지한 문자열로.
        """
        rng = self._rng
        int_m = re.match(r"^[+-]?[\d,]+", original.strip())
        if not int_m:
            return "0"
        head = int_m.group(0)
        tail = original.strip()[len(head):]
        sign = "-" if head.startswith("-") else ""
        dec_m = re.match(r"^\.(\d+)", original.strip()[len(head):].lstrip())
        # 정수부 자릿수 (쉼표 제외)
        int_digits = len(re.sub(r"\D", "", head)) or 1
        lo, hi = (0, 9) if int_digits == 1 else (10 ** (int_digits - 1), 10 ** int_digits - 1)
        fake_int = rng.randint(lo, hi)
        if dec_m:
            k = len(dec_m.group(1))
            fake_dec = rng.randint(0, 10 ** k - 1)
            num = f"{sign}{fake_int}.{fake_dec:0{k}d}"
            tail = tail[len(dec_m.group(0)):]
        else:
            num = f"{sign}{fake_int}"
        if "," in head:
            # 텍스트 셀의 천단위 구분 유지
            num = f"{sign}{fake_int:,}" + (f".{fake_dec:0{k}d}" if dec_m else "")
        return num + tail
