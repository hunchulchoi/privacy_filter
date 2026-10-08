"""엑셀 개인정보 가명 변환 API.

보안 규칙: 파일명·셀 값·암호·매핑표는 로그에 남기지 않는다 (ID·건수만 기록).
"""
from __future__ import annotations

import asyncio
import io
import logging
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .detector import FileKind
from .excel_io import ReadError
from .fields import FIELD_LABELS
from .jobs import STATUS_LABELS, JobLimitError, manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


async def _sweeper():
    while True:
        await asyncio.sleep(60)
        manager.sweep_expired()


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_sweeper())
    yield
    task.cancel()


app = FastAPI(title="엑셀 개인정보 가명 변환", lifespan=lifespan)
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _job(job_id: str):
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "작업이 만료되었거나 존재하지 않습니다")
    return job


def _file(job, file_id: str):
    entry = job.files.get(file_id)
    if entry is None:
        raise HTTPException(404, "파일을 찾을 수 없습니다")
    return entry


def _entry_view(e) -> dict:
    return {
        "id": e.id, "name": e.name, "size": e.size,
        "status": e.status, "status_label": STATUS_LABELS[e.status],
        "kind": e.kind.value if e.kind else None,
        "message": e.message,
        "needs_password": e.status == "need_password",
        "confirmed": e.confirmed,
        "result_name": e.result_name or None,
        "stats": e.stats or None,
    }


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon")


@app.get("/runtime/core.zip", include_in_schema=False)
def browser_core():
    """Serve application code only; browser processing never uploads file data."""
    buf = io.BytesIO()
    modules = ("__init__", "detector", "excel_io", "fields", "masking", "pseudonyms", "jobs", "browser_bridge")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for module in modules:
            archive.write(STATIC_DIR.parent / f"{module}.py", f"app/{module}.py")
    return Response(buf.getvalue(), media_type="application/zip", headers={"Cache-Control": "no-store"})


@app.post("/api/jobs")
def create_job():
    job = manager.create()
    return {"job_id": job.id}


@app.post("/api/jobs/{job_id}/files")
async def upload_files(job_id: str, files: list[UploadFile] = File(...)):
    job = _job(job_id)
    out = []
    for uf in files:
        data = await uf.read()
        try:
            entry = manager.add_file(job, uf.filename or "file", data)
        except JobLimitError as e:
            out.append({"name": uf.filename, "error": e.message})
            continue
        out.append(_entry_view(entry))
    return {"files": out}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = _job(job_id)
    return {"job_id": job.id, "files": [_entry_view(e) for e in job.files.values()]}


class PasswordIn(BaseModel):
    password: str


@app.post("/api/jobs/{job_id}/files/{file_id}/password")
def submit_password(job_id: str, file_id: str, body: PasswordIn):
    job = _job(job_id)
    entry = _file(job, file_id)
    ok = manager.submit_password(entry, body.password)
    return {"ok": ok, "file": _entry_view(entry)}


@app.get("/api/jobs/{job_id}/files/{file_id}/analysis")
def analysis(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    if entry.status not in ("need_columns", "ready", "transforming", "done"):
        raise HTTPException(400, "분석할 수 없는 상태입니다")
    try:
        sheets = manager.analyze(entry)
    except (ReadError, JobLimitError) as e:
        entry.status = "failed"
        entry.message = getattr(e, "message", str(e))
        raise HTTPException(400, entry.message)
    return {"sheets": sheets, "field_labels": FIELD_LABELS}


class SelectionsIn(BaseModel):
    # {sheet_name: {"header_row": int, "columns": {"3": "phone"}}}
    sheets: dict[str, dict]


@app.post("/api/jobs/{job_id}/files/{file_id}/selections")
def set_selections(job_id: str, file_id: str, body: SelectionsIn):
    job = _job(job_id)
    entry = _file(job, file_id)
    valid = set(FIELD_LABELS)
    for sheet, sel in body.sheets.items():
        for col, ftype in (sel.get("columns") or {}).items():
            if ftype and ftype not in valid:
                raise HTTPException(400, "지원하지 않는 필드 유형입니다")
    manager.set_selections(entry, body.sheets)
    return {"preview": manager.preview(entry)}


@app.get("/api/jobs/{job_id}/files/{file_id}/preview")
def preview(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    return manager.preview(entry)


@app.post("/api/jobs/{job_id}/files/{file_id}/confirm")
def confirm(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    if entry.status != "need_columns":
        raise HTTPException(400, "확인할 수 없는 상태입니다")
    if not entry.confirmed:
        raise HTTPException(400, "변환할 열이 선택되지 않았습니다")
    entry.status = "ready"
    entry.message = ""
    return {"file": _entry_view(entry)}


@app.post("/api/jobs/{job_id}/files/{file_id}/unconfirm")
def unconfirm(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    if entry.status == "ready":
        entry.status = "need_columns"
    return {"file": _entry_view(entry)}


@app.post("/api/jobs/{job_id}/transform")
def transform(job_id: str):
    job = _job(job_id)
    ready = [f for f in job.files.values() if f.status == "ready"]
    if not ready:
        raise HTTPException(400, "변환 준비된 파일이 없습니다")
    manager.transform(job)
    return {"files": [_entry_view(e) for e in job.files.values()]}


@app.get("/api/jobs/{job_id}/files/{file_id}/download")
def download_file(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    if entry.status != "done" or not entry.result_bytes:
        raise HTTPException(404, "다운로드할 결과가 없습니다")
    name = entry.result_name.encode("utf-8").decode("latin-1", "ignore") or "result.xlsx"
    from urllib.parse import quote
    return Response(
        content=entry.result_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(entry.result_name)}"},
    )


@app.get("/api/jobs/{job_id}/download.zip")
def download_zip(job_id: str):
    job = _job(job_id)
    z = manager.zip_results(job)
    if z is None:
        raise HTTPException(404, "완료된 결과가 없습니다")
    return Response(
        content=z, media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=pseudonymized_results.zip"},
    )


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    manager.delete(job_id)
    return {"ok": True}


@app.delete("/api/jobs/{job_id}/files/{file_id}")
def delete_file(job_id: str, file_id: str):
    job = _job(job_id)
    entry = _file(job, file_id)
    entry.clear_sensitive()
    del job.files[file_id]
    return {"ok": True}
