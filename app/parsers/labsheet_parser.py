from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
from docx import Document


@dataclass
class ParsedExercise:
    title: str
    problem_statement: str = ""
    dataset_details: str = ""


@dataclass
class ParsedLabSheet:
    lab_sheet_label: str = "LAB SHEET 1"
    experiment_title: str = "MACHINE LEARNING EXPERIMENT"
    aim: str = ""
    introduction: str = ""
    dataset_details: str = ""
    exercises: list[ParsedExercise] = field(default_factory=list)
    raw_text: str = ""


def extract_text_from_file(file_path: Path) -> str:
    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        doc = pymupdf.open(str(file_path))
        pages = [page.get_text("text") for page in doc]
        doc.close()
        return "\n".join(pages)
    if suffix == ".docx":
        doc = Document(str(file_path))
        parts: list[str] = []
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts)
    if suffix in {".txt", ".md", ".rst"}:
        return file_path.read_text(encoding="utf-8", errors="replace")
    raise ValueError(f"Unsupported lab sheet format: {suffix}. Use PDF, DOCX, TXT, or MD.")


_LABSHEET_RE = re.compile(
    r"^\s*((?:LAB\s*SHEET|LABSHEET|(?:LABORATORY\s+)?EXPERIMENT)\s*[-:#]?\s*\d+)\b(.*)$",
    re.IGNORECASE,
)

_SECTION_RE = re.compile(
    r"^\s*(?:\d+[\.\)]\s*)?(Aim|Objective|Objectives|Introduction(?:\s+and\s+key\s+concepts)?|Theory|Background|Dataset(?:\s+Details?)?(?:\s+and\s+learning\s+resources)?|Problem\s+Statement|Procedure|Methodology|Learning\s+outcomes|Questions?|Exercises?|Tasks?)\s*(?::\s*(.*)|$)",
    re.IGNORECASE,
)

_SUBSECTION_STOP_RE = re.compile(r"^\s*\d+\.\d+\s+")
_MAJOR_SECTION_RE = re.compile(r"^\s*(\d+)\.\s+[A-Z]")

_EXERCISE_RE = re.compile(
    r"^\s*(?:(?:Exercise|Problem|Question|Task|Part)\s+(?:(\d+)|([A-Z]))|Q\.?\s*[-:#]?\s*(\d+))(?:\s*[:.\-–—\)]\s*(.*)|\s*)$",
    re.IGNORECASE,
)


def _clean_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw).strip()
        lines.append(line)
    return lines


def parse_labsheet_text(raw_text: str, filename_hint: str = "") -> ParsedLabSheet:
    lines = _clean_lines(raw_text)
    result = ParsedLabSheet(raw_text=raw_text.strip())

    # 1. Detect lab sheet label & title (scan up to 250 lines in case page 1 is a rubric/cover)
    title_idx = -1
    for i, line in enumerate(lines[:250]):
        if not line:
            continue
        m = _LABSHEET_RE.match(line)
        if m:
            label = re.sub(r"\s+", " ", m.group(1)).upper()
            label = re.sub(r"LABSHEET", "LAB SHEET", label)
            label = re.sub(r"LABORATORY\s+EXPERIMENT", "LAB SHEET", label)
            result.lab_sheet_label = label
            rest = m.group(2).strip(" :.-–—")
            if rest:
                result.experiment_title = rest.upper()
                title_idx = i
            else:
                # Look at next non-empty line for title if it isn't a section header
                for j in range(i + 1, min(i + 6, len(lines))):
                    nxt = lines[j]
                    if not nxt:
                        continue
                    if _SECTION_RE.match(nxt) or _EXERCISE_RE.match(nxt):
                        break
                    if not re.match(r"^(Department|Course|Date|Roll|Name|Experiment\s+No)\b", nxt, re.I):
                        result.experiment_title = nxt.upper()
                        title_idx = j
                        break
            break

    # Fallback title from filename or first meaningful non-header line
    if result.experiment_title == "MACHINE LEARNING EXPERIMENT":
        for i, line in enumerate(lines[:20]):
            if not line:
                continue
            if re.match(r"^(Department|23ECE|Name|Date|Roll|Course|Page\s+\d+|RUBRICS|MACHINE\s+LEARNING\s+LABORATORY)", line, re.I) or "___" in line:
                continue
            if _SECTION_RE.match(line) or _EXERCISE_RE.match(line):
                break
            if 4 <= len(line) <= 90:
                result.experiment_title = line.upper()
                title_idx = i
                break

    if result.lab_sheet_label == "LAB SHEET 1" and filename_hint:
        fm = re.search(r"(?:lab\s*sheet|labsheet|lab|exp(?:eriment)?)\s*[_-]?(\d+)", filename_hint, re.I)
        if fm:
            result.lab_sheet_label = f"LAB SHEET {fm.group(1)}"

    # 2. Walk through lines collecting sections and exercises
    current_section: str | None = None
    section_buffers: dict[str, list[str]] = {
        "aim": [],
        "introduction": [],
        "dataset": [],
    }
    exercises: list[ParsedExercise] = []
    current_ex: ParsedExercise | None = None

    start_idx = max(0, title_idx + 1)
    for line in lines[start_idx:]:
        if not line:
            if current_ex is not None and current_ex.problem_statement:
                current_ex.problem_statement += "\n"
            continue

        # Skip page numbers or recurring lab header footers
        if re.match(r"^(?:Page\s+\d+(?:\s+of\s+\d+)?|\d+)$", line, re.I):
            continue
        if re.match(r"^(?:Department\s+of\s+ECE|23ECE285)", line, re.I):
            continue

        ex_match = _EXERCISE_RE.match(line)
        if ex_match and (ex_match.group(1) or ex_match.group(3) or (ex_match.group(2) and ex_match.group(2).isupper())):
            if current_ex is not None:
                exercises.append(current_ex)
            ex_num = ex_match.group(1) or ex_match.group(3) or ex_match.group(2)
            ex_rest = (ex_match.group(4) or "").strip()
            current_ex = ParsedExercise(
                title=f"Exercise {ex_num}",
                problem_statement=ex_rest,
            )
            current_section = "exercise"
            continue

        sec_match = _SECTION_RE.match(line)
        if sec_match:
            sec_name = sec_match.group(1).lower()
            rest = (sec_match.group(2) or "").strip()
            if "learning outcomes" in sec_name:
                current_section = None
                continue
            if "aim" in sec_name or "objective" in sec_name:
                current_section = "aim"
                if rest:
                    section_buffers["aim"].append(rest)
                continue
            if any(k in sec_name for k in ("intro", "theory", "background")):
                current_section = "introduction"
                if rest and not rest.lower().startswith("and "):
                    section_buffers["introduction"].append(rest)
                continue
            if "dataset" in sec_name:
                current_section = "dataset"
                if rest:
                    section_buffers["dataset"].append(rest)
                continue
            if any(k in sec_name for k in ("exercise", "problem", "question", "task")):
                current_section = "exercise_area"
                if rest and current_ex is None:
                    current_ex = ParsedExercise(title="Exercise 1", problem_statement=rest)
                elif rest and current_ex is not None:
                    current_ex.problem_statement = (current_ex.problem_statement + "\n" + rest).strip()
                continue

        # Stop capturing aim/introduction when hitting an unrelated major numbered section (e.g. "5. Python functions...")
        if current_section in ("aim", "introduction") and _MAJOR_SECTION_RE.match(line):
            current_section = None
            continue

        # Skip raw table/subsection boundaries inside introduction (e.g. "3.2 Data modalities")
        if current_section == "introduction" and _SUBSECTION_STOP_RE.match(line):
            if section_buffers["introduction"]:
                current_section = None
            continue

        if current_ex is not None and current_section == "exercise":
            if current_ex.problem_statement:
                current_ex.problem_statement += " " + line
            else:
                current_ex.problem_statement = line
        elif current_section in section_buffers:
            section_buffers[current_section].append(line)
        elif current_section == "exercise_area":
            # Numbered items inside Exercises/Questions section like "1. Load the dataset..."
            num_m = re.match(r"^(\d+)[\.\)]\s+(.+)$", line)
            if num_m:
                if current_ex is not None:
                    exercises.append(current_ex)
                current_ex = ParsedExercise(
                    title=f"Exercise {num_m.group(1)}",
                    problem_statement=num_m.group(2).strip(),
                )
            else:
                if current_ex is None:
                    current_ex = ParsedExercise(title="Exercise 1", problem_statement=line)
                else:
                    current_ex.problem_statement += " " + line

    if current_ex is not None:
        exercises.append(current_ex)

    # Clean up whitespace in exercises
    for ex in exercises:
        ex.problem_statement = re.sub(r"\n{3,}", "\n\n", ex.problem_statement).strip()

    result.aim = "\n".join(section_buffers["aim"]).strip()
    result.introduction = "\n".join(section_buffers["introduction"]).strip()
    result.dataset_details = "\n".join(section_buffers["dataset"]).strip()
    result.exercises = exercises

    # Note: when no explicit Exercise/Problem sections exist in the lab sheet
    # (for example, when exercises are uploaded as separate .ipynb notebooks),
    # keep result.exercises empty so ipynb_parser can generate clean per-notebook exercises.
    return result


def parse_labsheet_file(file_path: Path) -> ParsedLabSheet:
    raw_text = extract_text_from_file(file_path)
    return parse_labsheet_text(raw_text, filename_hint=file_path.name)
