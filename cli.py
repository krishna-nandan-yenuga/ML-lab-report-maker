from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from app.latex.compiler import compile_latex_to_pdf
from app.latex.generator import write_latex_file
from app.models import LabRecordProject, ReportSettings, StudentInfo
from app.parsers.ai_enhancer import enhance_report_with_gemini
from app.parsers.ipynb_parser import build_report_from_inputs, parse_ipynb_file
from app.parsers.labsheet_parser import parse_labsheet_file


def _load_profile_defaults() -> dict[str, object]:
    p = Path(__file__).resolve().parent / "profile.json"
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def main() -> None:
    load_dotenv(Path(__file__).resolve().parent / ".env")
    prof = _load_profile_defaults()

    parser = argparse.ArgumentParser(description="Generate a LaTeX ML Lab Report PDF from a lab sheet and .ipynb file(s).")
    parser.add_argument("--labsheet", type=Path, default=None, help="Path to lab sheet (.pdf, .docx, .txt, .md)")
    parser.add_argument("--ipynb", type=Path, nargs="+", required=True, help="Path(s) to .ipynb notebook file(s)")
    parser.add_argument("--name", default=str(prof.get("name", "")), help="Student full name (defaults to profile.json)")
    parser.add_argument("--roll", default=str(prof.get("roll_number", "")), help="Student roll number (defaults to profile.json)")
    parser.add_argument("--date", default=datetime.now().strftime("%d/%m/%Y"), help="Date of submission (e.g. 15/12/2026)")
    parser.add_argument("--start-page", type=int, default=1, help="Starting page number (default: 1)")
    parser.add_argument("--department", default=str(prof.get("department", "Department of ECE")), help="Top-left header text")
    parser.add_argument("--course", default=str(prof.get("course_title", "23ECE285 -- Machine Learning Lab")), help="Top-right header text")
    parser.add_argument("--inference-style", choices=["blank", "ruled", "boxed"], default=str(prof.get("inference_style", "blank")))
    parser.add_argument("--ai", action="store_true", help="Enhance Aim/Introduction/Methodology using Gemini API")
    parser.add_argument("--output", type=Path, default=Path("lab_report.pdf"), help="Output PDF path")
    args = parser.parse_args()

    if not args.name or not args.roll:
        raise SystemExit("Student --name and --roll are required (or set them in profile.json).")

    with tempfile.TemporaryDirectory(prefix="ml_lab_report_") as tmp:
        work_dir = Path(tmp)
        fig_dir = work_dir / "figures"

        parsed_ls = parse_labsheet_file(args.labsheet) if args.labsheet else None
        nb_bundles = []
        for idx, nb_path in enumerate(args.ipynb, start=1):
            cells, md_notes = parse_ipynb_file(nb_path, figures_dir=fig_dir, prefix=f"nb{idx}")
            nb_bundles.append((nb_path.name, cells, md_notes))

        report = build_report_from_inputs(parsed_ls, nb_bundles)
        if args.ai:
            try:
                report = enhance_report_with_gemini(report, parsed_ls.raw_text if parsed_ls else "")
            except Exception as exc:
                print(f"Warning: AI enhancement skipped ({exc}); continuing with local parser.")

        project = LabRecordProject(
            student=StudentInfo(
                name=args.name,
                roll_number=args.roll,
                date_of_submission=args.date,
            ),
            settings=ReportSettings(
                department=args.department,
                course_title=args.course,
                starting_page=max(1, args.start_page),
                inference_style=args.inference_style,
            ),
            reports=[report],
        )

        write_latex_file(project, work_dir / "report.tex")
        res = compile_latex_to_pdf(work_dir, "report.tex")
        if not res.success or not res.pdf_path:
            raise SystemExit(f"Compilation failed:\n{res.error_message}\n{res.log_excerpt}")

        args.output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(res.pdf_path, args.output)
        print(f"Generated {args.output} ({res.page_count} pages, starting at page {args.start_page})")


if __name__ == "__main__":
    main()
