"""파일 시그니처와 암호화 여부 판별.

확장자와 내부 시그니처를 함께 검사한다.
암호화 여부를 파서 오류 한 종류만으로 추정하지 않는다.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from enum import Enum

import olefile


class FileKind(str, Enum):
    PLAIN_XLSX = "plain_xlsx"            # 지원되는 평문 엑셀
    PLAIN_XLS = "plain_xls"              # 평문 구형식 (읽기만, 결과는 xlsx)
    ENCRYPTED_XLSX = "encrypted_xlsx"    # 암호화가 확인된 엑셀
    ENCRYPTED_XLS = "encrypted_xls"      # 암호화된 구형식 (미지원)
    ENCRYPTION_SUSPECTED = "encryption_suspected"  # 암호화 징후, 식별 불확실
    NOT_EXCEL = "not_excel"              # 엑셀이 아닌 파일
    CORRUPT = "corrupt"                  # 손상/읽기 불가


@dataclass
class Detection:
    kind: FileKind
    message: str


MESSAGES = {
    FileKind.PLAIN_XLSX: "지원되는 엑셀 파일입니다",
    FileKind.PLAIN_XLS: "구형식(.xls) 파일입니다. 결과는 .xlsx로 저장됩니다",
    FileKind.ENCRYPTED_XLSX: "암호가 필요합니다",
    FileKind.ENCRYPTED_XLS: "암호화된 .xls 파일은 지원하지 않습니다. .xlsx로 다시 저장해 주세요",
    FileKind.ENCRYPTION_SUSPECTED: "암호화된 엑셀일 수 있습니다",
    FileKind.NOT_EXCEL: "지원되는 엑셀 파일이 아닙니다",
    FileKind.CORRUPT: "파일을 읽을 수 없습니다",
}

_ZIP_MAGIC = b"PK\x03\x04"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _is_xlsx_zip(data: bytes) -> bool | None:
    """ZIP 시그니처 파일이 xlsx 구조인지 확인한다.

    True: xlsx 구조 확인, False: zip이지만 xlsx 아님, None: zip도 아님/판독 불가.
    """
    if not data.startswith(_ZIP_MAGIC):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            return "xl/workbook.xml" in names or "[Content_Types].xml" in names
    except zipfile.BadZipFile:
        return None  # 손상된 zip — 판독 불가


def _ole_streams(data: bytes) -> list[str] | None:
    """OLE2 컨테이너의 스트림 목록. OLE2가 아니거나 손상이면 None."""
    if not data.startswith(_OLE2_MAGIC):
        return None
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            return ["/".join(p) for p in ole.listdir(streams=True, storages=False)]
    except Exception:
        return None


def detect(data: bytes, filename: str = "") -> Detection:
    """바이트와 파일명으로 파일 상태를 판별한다."""
    if not data:
        return Detection(FileKind.CORRUPT, "빈 파일입니다")

    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

    # 1) OOXML(zip) 시그니처
    zr = _is_xlsx_zip(data)
    if zr is True:
        return Detection(FileKind.PLAIN_XLSX, MESSAGES[FileKind.PLAIN_XLSX])
    if zr is False:
        # zip이지만 엑셀 구조가 아님 — 암호화 징후 없음
        return Detection(FileKind.NOT_EXCEL, MESSAGES[FileKind.NOT_EXCEL])
    if data.startswith(_ZIP_MAGIC):
        # zip 시그니처인데 읽기 실패 → 손상
        return Detection(FileKind.CORRUPT, "손상된 파일입니다")

    # 2) OLE2 시그니처
    if data.startswith(_OLE2_MAGIC):
        streams = _ole_streams(data)
        if streams is None:
            # OLE2 헤더는 있으나 파싱 실패 → 암호화 징후로 안내
            return Detection(FileKind.ENCRYPTION_SUSPECTED, MESSAGES[FileKind.ENCRYPTION_SUSPECTED])
        if "EncryptedPackage" in streams or "EncryptionInfo" in streams:
            # 암호화된 OOXML (확장자와 무관하게 내부 형식 기준)
            return Detection(FileKind.ENCRYPTED_XLSX, MESSAGES[FileKind.ENCRYPTED_XLSX])
        if any(s in ("Workbook", "Book") for s in streams):
            # 구형식 바이너리. 암호화 여부는 FILEPASS 레코드로 확인
            try:
                if _xls_is_encrypted(data):
                    return Detection(FileKind.ENCRYPTED_XLS, MESSAGES[FileKind.ENCRYPTED_XLS])
            except Exception:
                return Detection(FileKind.CORRUPT, "파일을 읽을 수 없습니다")
            return Detection(FileKind.PLAIN_XLS, MESSAGES[FileKind.PLAIN_XLS])
        # OLE2지만 엑셀도 암호화 OOXML도 아님 (예: .doc/.ppt 이름 바꾼 파일)
        return Detection(FileKind.NOT_EXCEL, MESSAGES[FileKind.NOT_EXCEL])

    # 3) 시그니처 없음 — 일반 텍스트 등을 .xlsx로 이름만 바꾼 경우
    #    암호화로 단정하지 않고 형식 오류로 안내
    return Detection(FileKind.NOT_EXCEL, MESSAGES[FileKind.NOT_EXCEL])


def _xls_is_encrypted(data: bytes) -> bool:
    """xlrd로 열어 암호화 여부를 확인한다."""
    import xlrd

    try:
        xlrd.open_workbook(file_contents=data, on_demand=True)
        return False
    except xlrd.XLRDError as e:
        msg = str(e).lower()
        if "encrypt" in msg or "password" in msg:
            return True
        raise
