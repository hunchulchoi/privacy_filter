"""Local RPC adapter executed only inside the browser's Python worker."""
from __future__ import annotations

import gc
import json
import logging

from .excel_io import ReadError
from .fields import FIELD_LABELS
from .jobs import JobLimitError, STATUS_LABELS, manager

# No Python diagnostics containing file metadata are written to the console.
logging.disable(logging.CRITICAL)


def view(entry):
    return {
        "id": entry.id, "name": entry.name, "size": entry.size,
        "status": entry.status, "status_label": STATUS_LABELS[entry.status],
        "kind": entry.kind.value if entry.kind else None,
        "message": entry.message, "result_name": entry.result_name or None,
        "stats": entry.stats or None,
    }


def dispatch(action: str, payload_json: str, binary=None):
    payload = json.loads(payload_json)
    if action == "create":
        return {"job_id": manager.create().id}
    if action == "sweep":
        manager.sweep_expired()
        gc.collect()
        return {}
    job = manager.get(payload["job_id"])
    if job is None:
        return {"error": "작업이 만료되었습니다. 새 작업을 시작해 주세요."}
    if action == "add":
        try:
            entry = manager.add_file(job, payload["name"], bytes(binary))
        except JobLimitError as exc:
            return {"error": exc.message}
        return {"file": view(entry)}
    if action == "status":
        return {"files": [view(entry) for entry in job.files.values()]}
    if action == "transform":
        manager.transform(job)
        gc.collect()
        return {"files": [view(entry) for entry in job.files.values()]}
    if action == "zip":
        data = manager.zip_results(job)
        if data is None:
            return {"error": "다운로드할 결과가 없습니다"}
        return {"name": "pseudonymized_results.zip", "data": data}
    entry = job.files.get(payload.get("file_id"))
    if entry is None:
        return {"error": "파일을 찾을 수 없습니다"}
    if action == "analysis":
        try:
            sheets = manager.analyze(entry)
        except (ReadError, JobLimitError) as exc:
            entry.status = "failed"
            entry.message = str(exc)
            return {"error": entry.message}
        return {"sheets": sheets, "field_labels": FIELD_LABELS}
    if action == "password":
        ok = manager.submit_password(entry, payload["password"])
        # A loaded workbook no longer requires its password.
        entry.password = None
        return {"ok": ok, "file": view(entry)}
    if action == "selections":
        wb = manager._ensure_wb(entry)
        selections = {}
        for name, selected in payload["sheets"].items():
            if name not in wb.sheetnames:
                return {"error": "시트를 찾을 수 없습니다"}
            ws = wb[name]
            header = int(selected["header_row"])
            if not 1 <= header <= ws.max_row:
                return {"error": "헤더 행의 범위를 확인해 주세요"}
            columns = {}
            for column, kind in selected["columns"].items():
                if not kind:
                    continue
                if kind not in FIELD_LABELS or not 1 <= int(column) <= ws.max_column:
                    return {"error": "변환할 열의 범위를 확인해 주세요"}
                columns[column] = kind
            selections[name] = {"header_row": header, "columns": columns}
        manager.set_selections(entry, selections)
        return {"preview": manager.preview(entry)}
    if action == "confirm":
        if entry.status != "need_columns" or not entry.confirmed:
            return {"error": "변환할 열을 선택한 뒤 확인해 주세요"}
        entry.status = "ready"
        entry.message = ""
        return {"file": view(entry)}
    if action == "unconfirm":
        if entry.status == "ready":
            entry.status = "need_columns"
        return {"file": view(entry)}
    if action == "delete":
        entry.clear_sensitive()
        entry.result_bytes = None
        job.total_bytes -= entry.size
        del job.files[entry.id]
        gc.collect()
        return {}
    if action == "download":
        if entry.status != "done" or not entry.result_bytes:
            return {"error": "다운로드할 결과가 없습니다"}
        return {"name": entry.result_name, "data": entry.result_bytes}
    return {"error": "지원하지 않는 작업입니다"}
