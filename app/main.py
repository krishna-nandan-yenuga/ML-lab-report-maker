from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.latex.compiler import compile_latex_to_pdf
from app.latex.generator import write_latex_file
from app.models import LabRecordProject, ReportSettings, StudentInfo
from app.parsers.ai_enhancer import enhance_report_with_gemini, redact_secrets
from app.parsers.ipynb_parser import build_report_from_inputs, parse_ipynb_file
from app.parsers.labsheet_parser import ParsedLabSheet, parse_labsheet_file

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
PROFILE_PATH = BASE_DIR / "profile.json"
JOBS_DIR = BASE_DIR / ".jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR = Path(__file__).resolve().parent / "static"

MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB per uploaded file
MAX_NOTEBOOKS_PER_REQUEST = 12

_DANGEROUS_TEX_RE = re.compile(
    r"\\(?:input|include|openin|openout|immediate|write18|write|read|catcode|lstinputlisting|VerbatimInput|verbatiminput)\b|\^\^",
    re.IGNORECASE,
)


def _env_flag(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _allow_server_gemini_key() -> bool:
    return _env_flag("ALLOW_SERVER_GEMINI_KEY", True)


def _allow_raw_tex() -> bool:
    return _env_flag("ALLOW_RAW_TEX", False)


def _enable_server_profile_write() -> bool:
    return _env_flag("ENABLE_SERVER_PROFILE_WRITE", False)


app = FastAPI(title="ML Lab Report Maker", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class UserProfile(BaseModel):
    name: str = ""
    roll_number: str = ""
    department: str = "Department of ECE"
    course_title: str = "23ECE285 -- Machine Learning Lab"
    inference_style: str = "blank"
    inference_space_cm: float = 10.0


def _load_profile() -> UserProfile:
    if PROFILE_PATH.is_file():
        try:
            data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
            return UserProfile(**data)
        except Exception:
            pass
    return UserProfile()


def _safe_job_dir(job_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{4,64}", job_id):
        raise HTTPException(status_code=400, detail="Invalid job ID.")
    p = (JOBS_DIR / job_id).resolve()
    if p.parent != JOBS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Invalid job path.")
    return p


def _safe_filename(name: str) -> str:
    clean = Path(name).name
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", clean)
    return clean or "file"


async def _read_bounded(upload: UploadFile, label: str) -> bytes:
    data = await upload.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{label} exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MB upload limit.",
        )
    return data


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> dict[str, object]:
    server_ai_ready = _allow_server_gemini_key() and bool(os.environ.get("GEMINI_API_KEY"))
    return {
        "status": "ok",
        "pdflatex": bool(shutil.which("pdflatex")),
        "pdftoppm": bool(shutil.which("pdftoppm")),
        "gemini_env_configured": server_ai_ready,
        "allow_raw_tex": _allow_raw_tex(),
        "server_profile_write": _enable_server_profile_write(),
    }


@app.get("/api/profile")
def get_profile() -> dict[str, object]:
    return _load_profile().model_dump()


@app.post("/api/profile")
def save_profile(profile: UserProfile) -> dict[str, object]:
    if not _enable_server_profile_write():
        return {
            "saved_server": False,
            "profile": profile.model_dump(),
            "message": "Server profile write is disabled in multi-user mode; profile is saved in your browser.",
        }
    PROFILE_PATH.write_text(
        json.dumps(profile.model_dump(), indent=2),
        encoding="utf-8",
    )
    return {"saved_server": True, "profile": profile.model_dump()}


@app.post("/api/parse")
async def parse_inputs(
    labsheet: Optional[UploadFile] = File(default=None),
    notebooks: list[UploadFile] = File(default=[]),
    student_name: str = Form(default=""),
    roll_number: str = Form(default=""),
    date_of_submission: str = Form(default=""),
    department: str = Form(default="Department of ECE"),
    course_title: str = Form(default="23ECE285 -- Machine Learning Lab"),
    starting_page: int = Form(default=1),
    inference_style: str = Form(default="blank"),
    inference_space_cm: float = Form(default=10.0),
    use_ai: bool = Form(default=False),
    gemini_api_key: str = Form(default=""),
    job_id: str = Form(default=""),
    sheet_slot: int = Form(default=1),
) -> dict[str, object]:
    if not labsheet and not notebooks:
        raise HTTPException(status_code=400, detail="Please upload at least one .ipynb file or lab sheet.")
    if len(notebooks) > MAX_NOTEBOOKS_PER_REQUEST:
        raise HTTPException(status_code=400, detail=f"Too many notebooks uploaded (max {MAX_NOTEBOOKS_PER_REQUEST}).")

    active_job_id = job_id.strip() if job_id.strip() else uuid.uuid4().hex[:16]
    job_dir = _safe_job_dir(active_job_id)
    uploads_dir = job_dir / "uploads" / f"slot_{sheet_slot}"
    figures_dir = job_dir / "figures"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    parsed_ls: ParsedLabSheet | None = None
    if labsheet and labsheet.filename:
        ls_name = _safe_filename(labsheet.filename)
        ls_path = uploads_dir / ls_name
        ls_bytes = await _read_bounded(labsheet, f"Lab sheet '{ls_name}'")
        ls_path.write_bytes(ls_bytes)
        try:
            parsed_ls = await asyncio.to_thread(parse_labsheet_file, ls_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse lab sheet: {exc}") from exc

    nb_bundles = []
    for idx, nb_file in enumerate(notebooks, start=1):
        if not nb_file.filename:
            continue
        nb_name = _safe_filename(nb_file.filename)
        if not nb_name.lower().endswith(".ipynb"):
            raise HTTPException(status_code=400, detail=f"Unsupported notebook file '{nb_name}'. Expected .ipynb.")
        nb_path = uploads_dir / nb_name
        nb_bytes = await _read_bounded(nb_file, f"Notebook '{nb_name}'")
        nb_path.write_bytes(nb_bytes)
        try:
            cells, md_notes = await asyncio.to_thread(
                parse_ipynb_file,
                nb_path,
                figures_dir=figures_dir,
                prefix=f"s{sheet_slot}_nb{idx}",
                url_prefix=f"/api/jobs/{active_job_id}/figures",
            )
            nb_bundles.append((nb_name, cells, md_notes))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse notebook '{nb_name}': {exc}") from exc

    report = await asyncio.to_thread(build_report_from_inputs, parsed_ls, nb_bundles)

    ai_used = False
    ai_warning: str | None = None
    if use_ai:
        try:
            report = await asyncio.to_thread(
                enhance_report_with_gemini,
                report=report,
                labsheet_raw_text=parsed_ls.raw_text if parsed_ls else "",
                api_key=gemini_api_key,
                allow_server_key=_allow_server_gemini_key(),
            )
            ai_used = True
        except Exception as exc:
            ai_warning = redact_secrets(f"AI enhancement skipped: {exc}")

    project = LabRecordProject(
        job_id=active_job_id,
        student=StudentInfo(
            name=student_name.strip(),
            roll_number=roll_number.strip(),
            date_of_submission=date_of_submission.strip(),
        ),
        settings=ReportSettings(
            department=department.strip() or "Department of ECE",
            course_title=course_title.strip() or "23ECE285 -- Machine Learning Lab",
            starting_page=max(1, starting_page),
            inference_style=inference_style if inference_style in ("blank", "ruled", "boxed") else "blank",
            inference_space_cm=min(20.0, max(3.0, inference_space_cm)),
        ),
        reports=[report],
    )

    return {
        "job_id": active_job_id,
        "report": report.model_dump(),
        "project": project.model_dump(),
        "ai_used": ai_used,
        "ai_warning": ai_warning,
    }


@app.post("/api/compile")
def compile_project(project: LabRecordProject) -> dict[str, object]:
    active_job_id = project.job_id.strip() if project.job_id.strip() else uuid.uuid4().hex[:16]
    project.job_id = active_job_id
    job_dir = _safe_job_dir(active_job_id)
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "figures").mkdir(parents=True, exist_ok=True)

    tex_path = write_latex_file(project, job_dir / "report.tex")
    tex_source = tex_path.read_text(encoding="utf-8")
    res = compile_latex_to_pdf(job_dir, "report.tex")

    if not res.success:
        return {
            "success": False,
            "job_id": active_job_id,
            "tex_source": tex_source,
            "error_message": res.error_message,
            "log_excerpt": redact_secrets(res.log_excerpt),
        }

    safe_roll = re.sub(r"[^a-zA-Z0-9._-]+", "_", project.student.roll_number.strip() or "report")
    safe_label = re.sub(
        r"[^a-zA-Z0-9._-]+",
        "_",
        (project.reports[0].lab_sheet_label if project.reports else "lab_report"),
    )
    dl_name = f"{safe_label}_{safe_roll}.pdf"

    return {
        "success": True,
        "job_id": active_job_id,
        "page_count": res.page_count,
        "download_filename": dl_name,
        "pdf_url": f"/api/jobs/{active_job_id}/pdf",
        "download_pdf_url": f"/api/jobs/{active_job_id}/pdf?download=1&filename={dl_name}",
        "tex_url": f"/api/jobs/{active_job_id}/tex",
        "zip_url": f"/api/jobs/{active_job_id}/zip",
        "preview_urls": [
            f"/api/jobs/{active_job_id}/previews/{p.name}?v={uuid.uuid4().hex[:6]}"
            for p in res.page_images
        ],
        "tex_source": tex_source,
    }


class RawTexRequest(BaseModel):
    job_id: str
    tex_source: str
    download_filename: str = "lab_report.pdf"


@app.post("/api/compile-raw-tex")
def compile_raw_tex(req: RawTexRequest) -> dict[str, object]:
    if not _allow_raw_tex():
        raise HTTPException(
            status_code=403,
            detail="Direct raw LaTeX compilation is disabled on this server (set ALLOW_RAW_TEX=true for local editing).",
        )
    if _DANGEROUS_TEX_RE.search(req.tex_source):
        raise HTTPException(
            status_code=400,
            detail="Restricted LaTeX command detected (\\input, \\include, \\write18, \\openin, etc. are disallowed).",
        )

    job_dir = _safe_job_dir(req.job_id)
    if not job_dir.exists():
        raise HTTPException(status_code=404, detail="Job workspace not found.")

    tex_path = job_dir / "report.tex"
    tex_path.write_text(req.tex_source, encoding="utf-8")
    res = compile_latex_to_pdf(job_dir, "report.tex")

    if not res.success:
        return {
            "success": False,
            "job_id": req.job_id,
            "tex_source": req.tex_source,
            "error_message": res.error_message,
            "log_excerpt": redact_secrets(res.log_excerpt),
        }

    dl_name = _safe_filename(req.download_filename)
    if not dl_name.lower().endswith(".pdf"):
        dl_name += ".pdf"

    return {
        "success": True,
        "job_id": req.job_id,
        "page_count": res.page_count,
        "download_filename": dl_name,
        "pdf_url": f"/api/jobs/{req.job_id}/pdf",
        "download_pdf_url": f"/api/jobs/{req.job_id}/pdf?download=1&filename={dl_name}",
        "tex_url": f"/api/jobs/{req.job_id}/tex",
        "zip_url": f"/api/jobs/{req.job_id}/zip",
        "preview_urls": [
            f"/api/jobs/{req.job_id}/previews/{p.name}?v={uuid.uuid4().hex[:6]}"
            for p in res.page_images
        ],
        "tex_source": req.tex_source,
    }


@app.get("/api/jobs/{job_id}/figures/{filename}")
def get_figure(job_id: str, filename: str) -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    fpath = job_dir / "figures" / _safe_filename(filename)
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="Figure not found.")
    return FileResponse(str(fpath), media_type="image/png")


@app.get("/api/jobs/{job_id}/previews/{filename}")
def get_preview(job_id: str, filename: str) -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    fpath = job_dir / "previews" / _safe_filename(filename)
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="Preview page not found.")
    return FileResponse(str(fpath), media_type="image/png")


@app.get("/api/jobs/{job_id}/pdf")
def get_pdf(job_id: str, download: int = 0, filename: str = "lab_report.pdf") -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    fpath = job_dir / "report.pdf"
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="Compiled PDF not found.")
    clean_name = _safe_filename(filename)
    disposition = "attachment" if download else "inline"
    return FileResponse(
        str(fpath),
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{clean_name}"'},
    )


@app.get("/api/jobs/{job_id}/tex")
def get_tex(job_id: str) -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    fpath = job_dir / "report.tex"
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="LaTeX source not found.")
    return FileResponse(
        str(fpath),
        media_type="application/x-tex",
        headers={"Content-Disposition": 'attachment; filename="report.tex"'},
    )


@app.get("/api/jobs/{job_id}/zip")
def get_zip(job_id: str) -> FileResponse:
    job_dir = _safe_job_dir(job_id)
    fpath = job_dir / "lab_report_bundle.zip"
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="ZIP bundle not found.")
    return FileResponse(
        str(fpath),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="lab_report_bundle.zip"'},
    )
