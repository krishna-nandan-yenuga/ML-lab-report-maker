from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf


def _sanitized_tex_env() -> dict[str, str]:
    """Minimal environment for pdflatex/pdftoppm without server secrets (e.g. API keys)."""
    keep_keys = ("PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "LC_CTYPE")
    env = {k: os.environ[k] for k in keep_keys if k in os.environ}
    env["openin_any"] = "p"
    env["openout_any"] = "p"
    return env


@dataclass
class CompileResult:
    success: bool
    pdf_path: Path | None = None
    tex_path: Path | None = None
    zip_path: Path | None = None
    page_count: int = 0
    page_images: list[Path] = field(default_factory=list)
    log_excerpt: str = ""
    error_message: str = ""


def compile_latex_to_pdf(job_dir: Path, tex_filename: str = "report.tex") -> CompileResult:
    tex_path = job_dir / tex_filename
    if not tex_path.exists():
        return CompileResult(success=False, error_message="LaTeX source file not found.")

    if not shutil.which("pdflatex"):
        return CompileResult(success=False, error_message="pdflatex executable not found on PATH.")

    cmd = [
        "pdflatex",
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-halt-on-error",
        tex_filename,
    ]
    safe_env = _sanitized_tex_env()

    last_stdout = ""
    for _ in range(2):
        proc = subprocess.run(
            cmd,
            cwd=str(job_dir),
            env=safe_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        last_stdout = proc.stdout + "\n" + proc.stderr
        if proc.returncode != 0:
            log_file = job_dir / tex_filename.replace(".tex", ".log")
            log_tail = ""
            if log_file.exists():
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                # Extract error lines + context
                err_idx = next((i for i, ln in enumerate(lines) if ln.startswith("!")), None)
                if err_idx is not None:
                    log_tail = "\n".join(lines[max(0, err_idx - 2) : err_idx + 12])
                else:
                    log_tail = "\n".join(lines[-35:])
            return CompileResult(
                success=False,
                tex_path=tex_path,
                log_excerpt=log_tail or last_stdout[-2000:],
                error_message="LaTeX compilation failed. Check log excerpt for details.",
            )

    pdf_path = job_dir / tex_filename.replace(".tex", ".pdf")
    if not pdf_path.exists():
        return CompileResult(
            success=False,
            tex_path=tex_path,
            log_excerpt=last_stdout[-2000:],
            error_message="pdflatex exited 0 but PDF file was not produced.",
        )

    # Count pages using PyMuPDF
    doc = pymupdf.open(str(pdf_path))
    page_count = len(doc)
    doc.close()

    # Render PNG page previews using pdftoppm if available, else PyMuPDF
    preview_dir = job_dir / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    for old_png in preview_dir.glob("page-*.png"):
        old_png.unlink()

    page_images: list[Path] = []
    if shutil.which("pdftoppm"):
        subprocess.run(
            ["pdftoppm", "-png", "-r", "110", str(pdf_path), str(preview_dir / "page")],
            env=safe_env,
            capture_output=True,
            timeout=60,
        )
        page_images = sorted(preview_dir.glob("page-*.png"))

    if not page_images:
        doc = pymupdf.open(str(pdf_path))
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=110)
            out_png = preview_dir / f"page-{i:02d}.png"
            pix.save(str(out_png))
            page_images.append(out_png)
        doc.close()

    # Create downloadable ZIP bundle (report.pdf + report.tex + figures/)
    zip_path = job_dir / "lab_report_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(pdf_path, arcname="report.pdf")
        zf.write(tex_path, arcname="report.tex")
        fig_dir = job_dir / "figures"
        if fig_dir.exists():
            for fig in sorted(fig_dir.iterdir()):
                if fig.is_file():
                    zf.write(fig, arcname=f"figures/{fig.name}")

    return CompileResult(
        success=True,
        pdf_path=pdf_path,
        tex_path=tex_path,
        zip_path=zip_path,
        page_count=page_count,
        page_images=page_images,
        log_excerpt="",
    )
