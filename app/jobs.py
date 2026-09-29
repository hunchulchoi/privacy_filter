"""작업 묶음(Job) 상태 관리과 변환 실행.

- 모든 데이터는 메모리에만 유지 (디스크 미보관)
- 원본·암호·매핑은 작업 종료/만료 시 파기
- 한 파일의 실패가 다른 파일을 중단시키지 않음
"""
from __future__ import annotations

import io
import logging
import secrets
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field

from .detector import FileKind, detect
from .excel_io import BadPassword, ReadError, UnsupportedEncryption, cell_text_value, iter_sheet_cells, load_workbook
from .fields import analyze_column, suggest_header_row
from .masking import mask_value
from .pseudonyms import PseudonymStore

logger = logging.getLogger("privacy_filter.jobs")

# 자원 제한
MAX_FILES = 20
MAX_FILE_BYTES = 20 * 1024 * 1024        # 개별 20MB
MAX_TOTAL_BYTES = 100 * 1024 * 1024      # 묶음 전체 100MB
MAX_ROWS_PER_SHEET = 200_000
JOB_TTL_SECONDS = 30 * 60                # 30분 후 자동 파기


STATUS_LABELS = {
    "checking": "검사 중",
    "need_password": "암호 필요",
    "need_columns": "열 확인 필요",
    "ready": "변환 준비",
    "transforming": "변환 중",
    "done": "완료",
    "failed": "실패",
}


@dataclass
class FileEntry:
    id: str
    name: str                       # UI 표시용, 로그에 남기지 않음
    size: int
    status: str = "checking"
    kind: FileKind | None = None
    message: str = ""
    password: str | None = None     # 메모리에만 유지, 종료 시 파기
    data: bytes | None = None       # 원본 바이트, 메모리에만 유지
    wb: object | None = None        # 로드된 Workbook (분석/변환 공용)
    sheets: list[dict] = field(default_factory=list)   # 분석 결과 메타
    selections: dict = field(default_factory=dict)     # {sheet: {"header_row": int, "columns": {"1": "name"}}}
    confirmed: bool = False
    result_name: str = ""
    result_bytes: bytes | None = None
    stats: dict = field(default_factory=dict)

    def clear_sensitive(self):
        self.password = None
        self.data = None
        self.wb = None


@dataclass
class Job:
    id: str
    created_at: float
    store: PseudonymStore
    files: dict[str, FileEntry] = field(default_factory=dict)
    total_bytes: int = 0
    used_names: set = field(default_factory=set)

    def destroy(self):
        for f in self.files.values():
            f.clear_sensitive()
            f.result_bytes = None
        self.store = None


class JobLimitError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class JobManager:
    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], created_at=time.time(),
                  store=PseudonymStore(seed=secrets.randbelow(2**63)))
        with self._lock:
            self._jobs[job.id] = job
        logger.info("job created id=%s", job.id)
        return job

    def get(self, job_id: str) -> Job | None:
        job = self._jobs.get(job_id)
        if job and time.time() - job.created_at > JOB_TTL_SECONDS:
            self.delete(job_id)
            return None
        return job

    def delete(self, job_id: str):
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job:
            job.destroy()
            logger.info("job destroyed id=%s", job.id)

    def sweep_expired(self):
        now = time.time()
        for jid in [j.id for j in self._jobs.values() if now - j.created_at > JOB_TTL_SECONDS]:
            self.delete(jid)

    # --- 파일 추가 및 판별 -------------------------------------------------

    def add_file(self, job: Job, filename: str, data: bytes) -> FileEntry:
        if len(job.files) >= MAX_FILES:
            raise JobLimitError(f"파일은 최대 {MAX_FILES}개까지 업로드할 수 있습니다")
        if len(data) > MAX_FILE_BYTES:
            raise JobLimitError("파일 크기가 20MB를 초과했습니다")
        if job.total_bytes + len(data) > MAX_TOTAL_BYTES:
            raise JobLimitError("전체 업로드 크기가 100MB를 초과했습니다")

        entry = FileEntry(id=uuid.uuid4().hex[:10], name=filename, size=len(data))
        job.files[entry.id] = entry
        job.total_bytes += len(data)

        det = detect(data, filename)
        entry.kind = det.kind
        entry.message = det.message
        if det.kind in (FileKind.PLAIN_XLSX, FileKind.PLAIN_XLS):
            entry.data = data
            entry.status = "need_columns"
        elif det.kind in (FileKind.ENCRYPTED_XLSX, FileKind.ENCRYPTION_SUSPECTED):
            entry.data = data
            entry.status = "need_password"
        else:  # ENCRYPTED_XLS / NOT_EXCEL / CORRUPT
            entry.status = "failed"
        return entry

    def submit_password(self, entry: FileEntry, password: str) -> bool:
        """암호 검증. 성공 시 True, 틀리면 False(재입력 가능)."""
        if entry.status != "need_password" or entry.data is None:
            return False
        try:
            wb = load_workbook(entry.data, FileKind.ENCRYPTED_XLSX, password)
        except BadPassword:
            entry.message = "암호가 맞지 않습니다"
            return False
        except (ReadError, UnsupportedEncryption) as e:
            entry.status = "failed"
            entry.message = str(e)
            entry.clear_sensitive()
            return False
        entry.password = password
        entry.wb = wb
        entry.kind = FileKind.PLAIN_XLSX
        entry.status = "need_columns"
        entry.message = ""
        return True

    # --- 열 분석 / 미리보기 ------------------------------------------------

    def _ensure_wb(self, entry: FileEntry):
        if entry.wb is None:
            if entry.data is None:
                raise ReadError("파일 데이터가 없습니다")
            entry.wb = load_workbook(entry.data, entry.kind, entry.password)
        return entry.wb

    def analyze(self, entry: FileEntry) -> list[dict]:
        """시트별 헤더 추천 + 열 점수 분석."""
        wb = self._ensure_wb(entry)
        sheets = []
        for ws in wb.worksheets:
            if ws.max_row > MAX_ROWS_PER_SHEET:
                raise JobLimitError(f"시트 행 수가 {MAX_ROWS_PER_SHEET:,}행을 초과했습니다")
            rows_text = [
                [cell_text_value(c) for c in row]
                for row in ws.iter_rows(min_row=1, max_row=min(10, ws.max_row))
            ]
            header_row = suggest_header_row(rows_text)
            columns = []
            for col_idx in range(1, (ws.max_column or 0) + 1):
                header = cell_text_value(ws.cell(row=header_row, column=col_idx))
                values = [
                    t for c in iter_sheet_cells(ws, header_row, col_idx)
                    if (t := cell_text_value(c)) is not None
                ]
                if not values and not (header and header.strip()):
                    continue  # 완전히 빈 열은 제외
                ca = analyze_column(col_idx, ws.cell(row=1, column=col_idx).column_letter,
                                    header, values)
                columns.append({
                    "index": ca.index, "letter": ca.letter, "header": ca.header,
                    "nonempty_count": ca.nonempty_count, "sample_count": ca.sample_count,
                    "ambiguous": ca.ambiguous,
                    "scores": [vars(s) for s in ca.scores],
                })
            sheets.append({
                "name": ws.title, "header_row": header_row,
                "max_row": ws.max_row, "columns": columns,
            })
        entry.sheets = sheets
        return sheets

    def set_selections(self, entry: FileEntry, selections: dict):
        """사용자가 확정한 시트별 헤더 행 + 열→유형 매핑."""
        entry.selections = selections
        entry.confirmed = any(
            sel.get("columns") for sel in selections.values()
        )

    def preview(self, entry: FileEntry) -> dict:
        """선택된 열마다 마스킹 예시 최대 3개와 변환 예정 건수."""
        wb = self._ensure_wb(entry)
        out = {"sheets": []}
        for ws in wb.worksheets:
            sel = entry.selections.get(ws.title)
            if not sel or not sel.get("columns"):
                continue
            header_row = int(sel.get("header_row", 1))
            sheet_prev = {"name": ws.title, "fields": []}
            for col_s, ftype in sorted(sel["columns"].items(), key=lambda kv: int(kv[0])):
                col = int(col_s)
                seen, samples, count = set(), [], 0
                for cell in iter_sheet_cells(ws, header_row, col):
                    t = cell_text_value(cell)
                    if t is None:
                        continue
                    count += 1
                    if t not in seen and len(samples) < 3:
                        seen.add(t)
                        samples.append(mask_value(ftype, t))
                sheet_prev["fields"].append({
                    "column": col, "header": cell_text_value(ws.cell(row=header_row, column=col)) or "",
                    "type": ftype, "type_label": ftype, "count": count,
                    "samples": samples or [],
                    "empty": count == 0,
                })
            out["sheets"].append(sheet_prev)
        return out

    # --- 변환 실행 ---------------------------------------------------------

    def transform(self, job: Job) -> dict:
        """준비된 파일들을 변환한다. 한 파일 실패가 다른 파일을 막지 않는다."""
        results = {}
        for entry in job.files.values():
            if entry.status != "ready":
                continue
            entry.status = "transforming"
            try:
                self._transform_file(job, entry)
                entry.status = "done"
            except JobLimitError as e:
                entry.status = "failed"
                entry.message = e.message
            except Exception:
                logger.exception("transform failed job=%s file=%s", job.id, entry.id)
                entry.status = "failed"
                entry.message = "변환 중 오류가 발생했습니다"
            results[entry.id] = entry.status
        return results

    def _transform_file(self, job: Job, entry: FileEntry):
        wb = self._ensure_wb(entry)
        transformed = skipped = 0
        for ws in wb.worksheets:
            sel = entry.selections.get(ws.title)
            if not sel or not sel.get("columns"):
                continue
            header_row = int(sel.get("header_row", 1))
            for col_s, ftype in sel["columns"].items():
                for cell in iter_sheet_cells(ws, header_row, int(col_s)):
                    t = cell_text_value(cell)
                    if t is None:
                        skipped += 1
                        continue
                    pseudo = job.store.get(ftype, t)
                    if ftype == "amount" and cell.data_type == "n":
                        pseudo = _numeric_or_text(pseudo)
                    cell.value = pseudo
                    transformed += 1
        buf = io.BytesIO()
        wb.save(buf)
        entry.result_bytes = buf.getvalue()
        entry.result_name = self._result_name(job, entry.name)
        entry.stats = {"transformed": transformed, "skipped": skipped}
        entry.clear_sensitive()  # 원본·암호는 변환 후 즉시 파기

    def _result_name(self, job: Job, orig: str) -> str:
        stem = orig.rsplit(".", 1)[0] if "." in orig else orig
        base = f"{stem}_pseudonymized.xlsx"
        name, i = base, 2
        while name in job.used_names:
            name = f"{stem}_pseudonymized ({i}).xlsx"
            i += 1
        job.used_names.add(name)
        return name

    def zip_results(self, job: Job) -> bytes | None:
        """성공 결과만 ZIP으로. 원본·암호·매핑표는 포함하지 않는다."""
        done = [f for f in job.files.values() if f.status == "done" and f.result_bytes]
        if not done:
            return None
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in done:
                zf.writestr(f.result_name, f.result_bytes)
        return buf.getvalue()


def _numeric_or_text(v: str):
    """금액 가명을 숫자 셀에는 숫자로 기록하기 위한 변환."""
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


# 싱글톤 매니저
manager = JobManager()
