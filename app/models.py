from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class StudentInfo(BaseModel):
    name: str = ""
    roll_number: str = ""
    date_of_submission: str = ""


class ReportSettings(BaseModel):
    department: str = "Department of ECE"
    course_title: str = "23ECE285 -- Machine Learning Lab"
    starting_page: int = Field(default=1, ge=1)
    inference_style: Literal["blank", "ruled", "boxed"] = "blank"
    inference_space_cm: float = Field(default=10.0, ge=3.0, le=20.0)
    include_code_line_numbers: bool = False
    code_theme: Literal["academic_gray", "classic_bw"] = "academic_gray"
    max_output_lines: int = Field(default=60, ge=10, le=500)


class TableData(BaseModel):
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)


class OutputItem(BaseModel):
    kind: Literal["text", "table", "image", "error"]
    text: str = ""
    table: TableData | None = None
    image_filename: str = ""
    image_url: str = ""
    caption: str = ""
    include: bool = True


class CodeCellData(BaseModel):
    cell_index: int
    source: str = ""
    markdown_context: str = ""
    outputs: list[OutputItem] = Field(default_factory=list)
    include: bool = True


class ExerciseItem(BaseModel):
    title: str = "Exercise 1"
    problem_statement: str = ""
    dataset_details: str = ""
    methodology: str = ""
    cells: list[CodeCellData] = Field(default_factory=list)
    results_summary: str = ""


class LabSheetReport(BaseModel):
    lab_sheet_label: str = "LAB SHEET 1"
    experiment_title: str = "MACHINE LEARNING EXPERIMENT"
    aim: str = ""
    introduction: str = ""
    exercises: list[ExerciseItem] = Field(default_factory=list)
    include_inference: bool = True


class LabRecordProject(BaseModel):
    job_id: str = ""
    student: StudentInfo = Field(default_factory=StudentInfo)
    settings: ReportSettings = Field(default_factory=ReportSettings)
    reports: list[LabSheetReport] = Field(default_factory=list)
