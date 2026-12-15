from __future__ import annotations

import re
from pathlib import Path

from app.models import LabRecordProject, LabSheetReport, OutputItem, TableData

_UNICODE_TO_ASCII = {
    "\u2013": "--",  # en-dash
    "\u2014": "---",  # em-dash
    "\u2212": "-",  # minus sign
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u00a0": " ",  # nbsp
    "\u200b": "",   # zero-width space
    "\ufeff": "",   # BOM
    "\u00d7": "x",
    "\u00f7": "/",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2260": "!=",
    "\u2248": "~=",
    "\u2192": "->",
    "\u2190": "<-",
    "\u2022": "*",
    "\u00b0": " deg",
    "\u03bc": "u",
    "\u03b1": "alpha",
    "\u03b2": "beta",
    "\u03b3": "gamma",
    "\u03bb": "lambda",
    "\u03c3": "sigma",
    "\u2500": "-",
    "\u2502": "|",
    "\u250c": "+",
    "\u2510": "+",
    "\u2514": "+",
    "\u2518": "+",
    "\u251c": "+",
    "\u2524": "+",
    "\u252c": "+",
    "\u2534": "+",
    "\u253c": "+",
    "\u2550": "=",
    "\u2551": "|",
}


def normalize_ascii(text: str) -> str:
    for k, v in _UNICODE_TO_ASCII.items():
        text = text.replace(k, v)
    # Strip any remaining non-Latin1/non-ASCII chars safely for pdflatex
    return text.encode("ascii", errors="replace").decode("ascii")


def escape_latex(text: str) -> str:
    """Escape plain prose text safely for pdflatex."""
    text = normalize_ascii(text)
    replacements = [
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
        ("~", r"\textasciitilde{}"),
        ("^", r"\textasciicircum{}"),
    ]
    for old, new in replacements:
        text = text.replace(old, new)
    return text


def sanitize_listings(text: str) -> str:
    """Normalize text for inclusion inside lstlisting blocks."""
    text = normalize_ascii(text).replace("\t", "    ")
    # Prevent premature closing of lstlisting
    text = text.replace("\\end{lstlisting}", "\\end {lstlisting}")
    return text


def _format_prose_block(text: str) -> str:
    """Format prose, converting simple markdown/numbered lines into clean LaTeX."""
    text = text.strip()
    if not text:
        return ""

    # Strip simple markdown bold/italic markers gently before escaping
    lines = [ln.strip() for ln in text.splitlines()]
    # Detect numbered list blocks like "1. ...\n2. ..."
    non_empty = [ln for ln in lines if ln]
    if non_empty and all(re.match(r"^\d+[\.\)]\s+", ln) for ln in non_empty):
        items = [re.sub(r"^\d+[\.\)]\s+", "", ln) for ln in non_empty]
        out = ["\\begin{enumerate}[leftmargin=*,itemsep=2pt,topsep=2pt]"]
        for it in items:
            out.append(f"  \\item {escape_latex(it)}")
        out.append("\\end{enumerate}")
        return "\n".join(out)

    # Detect bulleted lists
    if non_empty and all(re.match(r"^[-*•]\s+", ln) for ln in non_empty):
        items = [re.sub(r"^[-*•]\s+", "", ln) for ln in non_empty]
        out = ["\\begin{itemize}[leftmargin=*,itemsep=2pt,topsep=2pt]"]
        for it in items:
            out.append(f"  \\item {escape_latex(it)}")
        out.append("\\end{itemize}")
        return "\n".join(out)

    paragraphs: list[str] = []
    buf: list[str] = []
    for ln in lines:
        if not ln:
            if buf:
                paragraphs.append(escape_latex(" ".join(buf)))
                buf.clear()
        else:
            # Strip leading markdown heading hashes in markdown_context
            clean_ln = re.sub(r"^#{1,6}\s+", "", ln)
            clean_ln = re.sub(r"\*\*(.+?)\*\*", r"\1", clean_ln)
            clean_ln = re.sub(r"`([^`]+)`", r"\1", clean_ln)
            buf.append(clean_ln)
    if buf:
        paragraphs.append(escape_latex(" ".join(buf)))

    return "\n\n".join(paragraphs)


def _truncate_output(text: str, max_lines: int) -> str:
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    kept = lines[:max_lines]
    omitted = len(lines) - max_lines
    kept.append(f"... [{omitted} additional output line(s) omitted for brevity]")
    return "\n".join(kept)


def _render_table_latex(table: TableData) -> str:
    cols = max(len(table.headers), max((len(r) for r in table.rows), default=0))
    if cols == 0:
        return ""

    col_spec = "l" * cols
    lines: list[str] = [
        "\\begin{table}[H]",
        "\\centering",
        "\\small",
    ]
    need_resize = cols > 5
    if need_resize:
        lines.append("\\resizebox{\\linewidth}{!}{%")
    lines.append(f"\\begin{{tabular}}{{{col_spec}}}")
    lines.append("\\toprule")
    if table.headers:
        hdr = " & ".join(f"\\textbf{{{escape_latex(h)}}}" for h in table.headers[:cols])
        lines.append(f"{hdr} \\\\")
        lines.append("\\midrule")
    for row in table.rows:
        padded = row[:cols] + [""] * max(0, cols - len(row))
        row_tex = " & ".join(escape_latex(c) for c in padded)
        lines.append(f"{row_tex} \\\\")
    lines.append("\\bottomrule")
    lines.append("\\end{tabular}")
    if need_resize:
        lines.append("}")
    lines.append("\\end{table}")
    return "\n".join(lines)


def _render_output_item(out: OutputItem, max_lines: int) -> str:
    if not out.include:
        return ""

    if out.kind == "text" and out.text.strip():
        body = sanitize_listings(_truncate_output(out.text.strip(), max_lines))
        return (
            "\\needspace{4\\baselineskip}\n"
            "\\noindent{\\small\\textit{Output:}}\\par\\nopagebreak\\vspace{2pt}\n"
            "\\begin{lstlisting}[style=outputblock]\n"
            f"{body}\n"
            "\\end{lstlisting}\n"
        )

    if out.kind == "error" and out.text.strip():
        body = sanitize_listings(_truncate_output(out.text.strip(), max_lines))
        return (
            "\\needspace{4\\baselineskip}\n"
            "\\noindent{\\small\\textit{Execution Error Output:}}\\par\\nopagebreak\\vspace{2pt}\n"
            "\\begin{lstlisting}[style=errorblock]\n"
            f"{body}\n"
            "\\end{lstlisting}\n"
        )

    if out.kind == "table" and out.table is not None:
        tbl_tex = _render_table_latex(out.table)
        if tbl_tex:
            return (
                "\\needspace{5\\baselineskip}\n"
                "\\noindent{\\small\\textit{Output Table:}}\\par\\nopagebreak\\vspace{2pt}\n"
                f"{tbl_tex}\n"
            )

    if out.kind == "image" and out.image_filename:
        fname = out.image_filename.strip()
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", fname) or ".." in fname:
            return ""
        cap = escape_latex(out.caption) if out.caption else ""
        cap_line = f"\\caption*{{{cap}}}\n" if cap else ""
        return (
            "\\begin{figure}[H]\n"
            "\\centering\n"
            f"\\includegraphics[width=0.82\\linewidth,height=0.38\\textheight,keepaspectratio]{{figures/{fname}}}\n"
            f"{cap_line}"
            "\\end{figure}\n"
        )

    return ""


def _render_inference_section(style: str, space_cm: float) -> str:
    lines = [
        "\\FloatBarrier",
        "\\needspace{6cm}",
        "\\labsection{Inference}",
    ]
    if style == "boxed":
        lines.append(
            f"\\noindent\\fbox{{\\parbox[t][{space_cm:.1f}cm]{{0.97\\linewidth}}{{\\hfill}}}}"
        )
    elif style == "ruled":
        line_count = max(4, int(space_cm / 0.85))
        lines.append("\\vspace{0.3cm}")
        for _ in range(line_count):
            lines.append("\\noindent\\textcolor{rulegray}{\\rule{\\linewidth}{0.4pt}}\\\\[0.65cm]")
    else:
        lines.append(f"\\vspace*{{{space_cm:.1f}cm}}")
    return "\n".join(lines) + "\n"


def _render_single_report(report: LabSheetReport, project: LabRecordProject, is_first_report: bool) -> str:
    parts: list[str] = []
    if not is_first_report:
        parts.append("\\clearpage")
    parts.append("\\thispagestyle{firstpage}")

    # Centered Lab Sheet Number & Experiment Title (Guideline 2)
    parts.append("\\begin{center}")
    parts.append(f"  {{\\Large\\bfseries {escape_latex(report.lab_sheet_label or 'LAB SHEET 1')}}}\\\\[4pt]")
    parts.append(f"  {{\\large\\bfseries {escape_latex(report.experiment_title or 'MACHINE LEARNING EXPERIMENT')}}}")
    parts.append("\\end{center}")
    parts.append("\\vspace{6pt}")

    # Student Details on First Page (Guideline 3)
    student_name = escape_latex(project.student.name or "Student Name")
    roll_no = escape_latex(project.student.roll_number or "Roll Number")
    date_sub = escape_latex(project.student.date_of_submission or "")

    parts.append("\\noindent")
    parts.append("\\begin{tabularx}{\\textwidth}{@{} X r @{}}")
    parts.append(f"  \\textbf{{Name of Student:}} {student_name} & \\textbf{{Roll No:}} {roll_no} \\\\[2pt]")
    if date_sub:
        parts.append(f"  \\textbf{{Date of Submission:}} {date_sub} & \\\\")
    parts.append("\\end{tabularx}")
    parts.append("\\par\\vspace{4pt}")
    parts.append("\\noindent\\rule{\\textwidth}{0.6pt}")
    parts.append("\\vspace{6pt}")

    # Aim (Guideline 4)
    if report.aim.strip():
        parts.append("\\labsection{Aim}")
        parts.append(_format_prose_block(report.aim))

    # Introduction (Guideline 5)
    if report.introduction.strip():
        parts.append("\\labsection{Introduction}")
        parts.append(_format_prose_block(report.introduction))

    # Experiment / Exercise (Guideline 6)
    for ex in report.exercises:
        parts.append(f"\\labsection{{{escape_latex(ex.title or 'Exercise')}}}")
        if ex.problem_statement.strip():
            parts.append(_format_prose_block(ex.problem_statement))

        if ex.dataset_details.strip():
            parts.append("\\labsubsection{Dataset Details}")
            parts.append(_format_prose_block(ex.dataset_details))

        if ex.methodology.strip():
            parts.append("\\labsubsection{Methodology}")
            parts.append(_format_prose_block(ex.methodology))

        included_cells = [c for c in ex.cells if c.include and (c.source.strip() or any(o.include for o in c.outputs))]
        if included_cells:
            parts.append("\\labsubsection{Implementation \\& Results}")
            for cell in included_cells:
                if cell.markdown_context.strip():
                    # Avoid repeating exact exercise title if already shown
                    md_clean = cell.markdown_context.strip()
                    if md_clean.lower().lstrip("# ").strip() != (ex.title or "").lower().strip():
                        parts.append(_format_prose_block(md_clean))
                if cell.source.strip():
                    code_clean = sanitize_listings(cell.source.strip())
                    parts.append("\\needspace{4\\baselineskip}")
                    parts.append("\\begin{lstlisting}[style=pythoncode]")
                    parts.append(code_clean)
                    parts.append("\\end{lstlisting}")
                for out in cell.outputs:
                    rendered = _render_output_item(out, project.settings.max_output_lines)
                    if rendered:
                        parts.append(rendered)

        if ex.results_summary.strip():
            parts.append("\\labsubsection{Results Summary}")
            parts.append(_format_prose_block(ex.results_summary))

    # Inference (Handwritten) (Guideline 7)
    if report.include_inference:
        parts.append(
            _render_inference_section(
                style=project.settings.inference_style,
                space_cm=project.settings.inference_space_cm,
            )
        )

    return "\n\n".join(parts)


def generate_latex_document(project: LabRecordProject) -> str:
    """Generate a complete LaTeX source document conforming to all lab report guidelines."""
    dept = escape_latex(project.settings.department or "Department of ECE")
    course = escape_latex(project.settings.course_title or "23ECE285 -- Machine Learning Lab")
    student_name = escape_latex(project.student.name or "Student Name")
    roll_no = escape_latex(project.student.roll_number or "Roll Number")
    start_page = max(1, project.settings.starting_page)

    numbers_opt = "left, numberstyle=\\tiny\\color{gray}, stepnumber=1, numbersep=8pt," if project.settings.include_code_line_numbers else "numbers=none,"
    if project.settings.code_theme == "classic_bw":
        keyword_color = "black"
        comment_color = "darkgray"
        string_color = "black"
    else:
        keyword_color = "codekw"
        comment_color = "codecomment"
        string_color = "codestr"

    preamble = rf"""\documentclass[11pt,a4paper]{{article}}

\usepackage[top=0.85in,bottom=0.85in,left=0.85in,right=0.85in,headheight=15pt,headsep=18pt,footskip=26pt]{{geometry}}
\usepackage[T1]{{fontenc}}
\usepackage[utf8]{{inputenc}}
\usepackage{{mathptmx}}
\usepackage{{inconsolata}}
\usepackage{{microtype}}
\usepackage{{fancyhdr}}
\usepackage{{graphicx}}
\usepackage{{float}}
\usepackage{{placeins}}
\usepackage{{caption}}
\usepackage{{needspace}}
\usepackage{{booktabs}}
\usepackage{{tabularx}}
\usepackage{{enumitem}}
\usepackage{{xcolor}}
\usepackage{{listings}}
\usepackage{{upquote}}
\usepackage[hidelinks]{{hyperref}}

\definecolor{{codebg}}{{RGB}}{{244,245,247}}
\definecolor{{outbg}}{{RGB}}{{250,250,251}}
\definecolor{{outborder}}{{RGB}}{{210,214,220}}
\definecolor{{errbg}}{{RGB}}{{254,242,242}}
\definecolor{{errborder}}{{RGB}}{{220,38,38}}
\definecolor{{codekw}}{{RGB}}{{0,51,153}}
\definecolor{{codecomment}}{{RGB}}{{90,105,120}}
\definecolor{{codestr}}{{RGB}}{{140,45,25}}
\definecolor{{rulegray}}{{RGB}}{{195,200,210}}

\lstdefinestyle{{pythoncode}}{{
  language=Python,
  backgroundcolor=\color{{codebg}},
  basicstyle=\ttfamily\footnotesize,
  keywordstyle=\color{{{keyword_color}}}\bfseries,
  commentstyle=\color{{{comment_color}}}\itshape,
  stringstyle=\color{{{string_color}}},
  showstringspaces=false,
  breaklines=true,
  breakatwhitespace=true,
  columns=flexible,
  keepspaces=true,
  aboveskip=8pt,
  belowskip=8pt,
  xleftmargin=12pt,
  xrightmargin=12pt,
  framexleftmargin=8pt,
  framexrightmargin=8pt,
  framextopmargin=5pt,
  framexbottommargin=5pt,
  frame=single,
  rulecolor=\color{{codebg}},
  {numbers_opt}
}}

\lstdefinestyle{{outputblock}}{{
  backgroundcolor=\color{{outbg}},
  basicstyle=\ttfamily\footnotesize,
  showstringspaces=false,
  breaklines=true,
  breakatwhitespace=false,
  columns=flexible,
  keepspaces=true,
  aboveskip=4pt,
  belowskip=8pt,
  xleftmargin=12pt,
  xrightmargin=12pt,
  framexleftmargin=8pt,
  framexrightmargin=8pt,
  framextopmargin=4pt,
  framexbottommargin=4pt,
  frame=leftline,
  framerule=1.5pt,
  rulecolor=\color{{outborder}},
  numbers=none,
}}

\lstdefinestyle{{errorblock}}{{
  backgroundcolor=\color{{errbg}},
  basicstyle=\ttfamily\footnotesize,
  showstringspaces=false,
  breaklines=true,
  columns=flexible,
  keepspaces=true,
  aboveskip=4pt,
  belowskip=8pt,
  xleftmargin=12pt,
  xrightmargin=12pt,
  framexleftmargin=8pt,
  framexrightmargin=8pt,
  framextopmargin=4pt,
  framexbottommargin=4pt,
  frame=leftline,
  framerule=1.5pt,
  rulecolor=\color{{errborder}},
  numbers=none,
}}

\setlength{{\parindent}}{{0pt}}
\setlength{{\parskip}}{{5pt}}

\newcommand{{\labsection}}[1]{{%
  \needspace{{4\baselineskip}}%
  \vspace{{8pt}}%
  \noindent{{\large\bfseries #1}}\par\nopagebreak\vspace{{3pt}}%
}}
\newcommand{{\labsubsection}}[1]{{%
  \needspace{{3\baselineskip}}%
  \vspace{{5pt}}%
  \noindent{{\normalsize\bfseries #1}}\par\nopagebreak\vspace{{2pt}}%
}}

% Page style for the first page of a lab sheet (Guideline 1 & 8)
\fancypagestyle{{firstpage}}{{%
  \fancyhf{{}}%
  \fancyhead[L]{{\small {dept}}}%
  \fancyhead[R]{{\small {course}}}%
  \fancyfoot[C]{{\small \thepage}}%
  \renewcommand{{\headrulewidth}}{{0pt}}%
  \renewcommand{{\footrulewidth}}{{0pt}}%
}}

% Page style from the second page onwards (Guideline 1 & 8)
\fancypagestyle{{reportpage}}{{%
  \fancyhf{{}}%
  \fancyhead[L]{{\small {dept}}}%
  \fancyhead[R]{{\small {course}}}%
  \fancyfoot[L]{{\small {student_name}}}%
  \fancyfoot[C]{{\small \thepage}}%
  \fancyfoot[R]{{\small {roll_no}}}%
  \renewcommand{{\headrulewidth}}{{0pt}}%
  \renewcommand{{\footrulewidth}}{{0pt}}%
}}

\pagestyle{{reportpage}}

\begin{{document}}
\setcounter{{page}}{{{start_page}}}
"""

    reports = project.reports or [LabSheetReport()]
    body_sections = [
        _render_single_report(rep, project, is_first_report=(idx == 0))
        for idx, rep in enumerate(reports)
    ]

    return preamble + "\n".join(body_sections) + "\n\\end{document}\n"


def write_latex_file(project: LabRecordProject, output_path: Path) -> Path:
    tex_src = generate_latex_document(project)
    output_path.write_text(tex_src, encoding="utf-8")
    return output_path
