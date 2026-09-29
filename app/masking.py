"""변환 전 미리보기 마스킹 — 원본 일부만 감춘 표시.

최종 가명과는 다른 값이며, 원본 전체 값은 화면에 노출하지 않는다.
"""
from __future__ import annotations

import re

_SEOUL_LIKE = re.compile(
    r"^(서울특별시|서울|부산광역시|부산|대구광역시|대구|인천광역시|인천|광주광역시|광주|"
    r"대전광역시|대전|울산광역시|울산|세종특별자치시|세종|경기도|경기|강원특별자치도|강원도|강원|"
    r"충청북도|충북|충청남도|충남|전라북도|전북|전라남도|전남|경상북도|경북|경상남도|경남|"
    r"제주특별자치도|제주도|제주)\b"
)


def mask_value(field_type: str, text: str) -> str:
    t = text.strip()
    if field_type == "name":
        return _mask_name(t)
    if field_type == "company":
        return _mask_company(t)
    if field_type == "address":
        return _mask_address(t)
    if field_type == "phone":
        return _mask_phone(t)
    if field_type == "email":
        return _mask_email(t)
    if field_type == "rrn":
        return "******-*******"
    if field_type == "account":
        return _mask_phone(t)   # 첫 그룹만 남기고 숫자 마스킹
    if field_type == "amount":
        return re.sub(r"\d", "*", t)  # 구분자·통화 기호만 남김 (예: *,***,***원)
    return "***"


def _mask_name(t: str) -> str:
    if len(t) <= 1:
        return "*"
    if len(t) == 2:
        return t[0] + "*"
    return t[0] + "*" * (len(t) - 2) + t[-1]


def _mask_company(t: str) -> str:
    if len(t) <= 2:
        return t[0] + "*"
    return t[:2] + "***"


def _mask_address(t: str) -> str:
    m = _SEOUL_LIKE.match(t)
    if m:
        return m.group(1) + " ***"
    return t[:2] + "***" if len(t) > 2 else t[0] + "*"


def _mask_phone(t: str) -> str:
    # 식별 가능한 앞 구분만 남기고 나머지 숫자를 *로
    parts = re.split(r"([\s\-().]+)", t)
    out, seen_digits = [], 0
    for p in parts:
        if not p:
            continue
        if re.fullmatch(r"\d+", p):
            if seen_digits == 0 and len(p) <= 3:
                out.append(p)
            else:
                out.append("*" * len(p))
            seen_digits += len(p)
        else:
            out.append(p)
    return "".join(out)


def _mask_email(t: str) -> str:
    if "@" not in t:
        return t[0] + "***"
    local, _domain = t.split("@", 1)
    head = local[0] if local else "*"
    return f"{head}***@****.***"
