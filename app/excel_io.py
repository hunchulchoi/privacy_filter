"""엑셀 읽기/복호화/쓰기.

- 평문 .xlsx: openpyxl로 직접 로드
- 암호화 .xlsx: msoffcrypto-tool로 복호화 후 openpyxl 로드
- 평문 .xls: xlrd로 읽어 openpyxl Workbook으로 변환 (결과는 항상 .xlsx)
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import openpyxl
import xlrd
from openpyxl.workbook import Workbook

from .detector import FileKind


class BadPassword(Exception):
    """암호가 맞지 않을 때."""


class UnsupportedEncryption(Exception):
    """지원하지 않는 암호 방식일 때."""


class ReadError(Exception):
    """파일을 읽을 수 없을 때."""


def load_workbook(data: bytes, kind: FileKind, password: str | None = None) -> Workbook:
    """파일 바이트를 openpyxl Workbook으로 로드한다."""
    if kind == FileKind.ENCRYPTED_XLSX:
        data = _decrypt_ooxml(data, password)
        kind = FileKind.PLAIN_XLSX
    if kind == FileKind.PLAIN_XLSX:
        try:
            return openpyxl.load_workbook(io.BytesIO(data))
        except Exception as e:
            raise ReadError("파일을 읽을 수 없습니다") from e
    if kind == FileKind.PLAIN_XLS:
        return _xls_to_workbook(data)
    raise ReadError("처리할 수 없는 파일 상태입니다")


def _decrypt_ooxml(data: bytes, password: str | None) -> bytes:
    import msoffcrypto

    if not password:
        raise BadPassword("암호가 필요합니다")
    try:
        office = msoffcrypto.OfficeFile(io.BytesIO(data))
        office.load_key(password=password)
        buf = io.BytesIO()
        office.decrypt(buf)
        return buf.getvalue()
    except msoffcrypto.exceptions.InvalidKeyError as e:
        raise BadPassword("암호가 맞지 않습니다") from e
    except Exception as e:
        msg = str(e).lower()
        if "password" in msg or "decrypt" in msg or "key" in msg:
            raise BadPassword("암호가 맞지 않습니다") from e
        raise UnsupportedEncryption("지원하지 않는 암호 방식입니다") from e


def _xls_to_workbook(data: bytes) -> Workbook:
    """xlrd Workbook을 openpyxl Workbook으로 변환한다 (값 중심, 서식 손실)."""
    try:
        book = xlrd.open_workbook(file_contents=data)
    except xlrd.XLRDError as e:
        if "encrypt" in str(e).lower():
            raise UnsupportedEncryption("암호화된 .xls는 지원하지 않습니다") from e
        raise ReadError("파일을 읽을 수 없습니다") from e
    except Exception as e:
        raise ReadError("파일을 읽을 수 없습니다") from e

    wb = Workbook()
    wb.remove(wb.active)
    for sh in book.sheets():
        ws = wb.create_sheet(title=sh.name[:31] or "Sheet")
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                value = _xls_value(book, sh, cell)
                if value is not None:
                    ws.cell(row=r + 1, column=c + 1, value=value)
    return wb


def _xls_value(book: xlrd.book.Book, sh: xlrd.sheet.Sheet, cell):
    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
        return None
    if cell.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate.xldate_as_datetime(cell.value, book.datemode)
        except Exception:
            return None
    if cell.ctype == xlrd.XL_CELL_BOOLEAN:
        return bool(cell.value)
    if cell.ctype == xlrd.XL_CELL_ERROR:
        return None  # 오류 셀은 변환하지 않고 비워 둠
    return cell.value


@dataclass
class CellText:
    row: int
    col: int
    text: str


def cell_text_value(cell) -> str | None:
    """셀의 텍스트 값. 수식·오류·빈 셀은 None (표본/변환 대상에서 제외)."""
    if cell.data_type == "f" or cell.data_type == "e":
        return None
    v = cell.value
    if v is None:
        return None
    if isinstance(v, str):
        return v if v.strip() else None
    return str(v)


def iter_sheet_cells(ws, header_row: int, col: int):
    """header_row 아래 데이터 행의 셀을 순회한다."""
    for row in ws.iter_rows(min_row=header_row + 1, min_col=col, max_col=col):
        yield row[0]
