from __future__ import annotations

import os
import re
from pydantic import BaseModel, Field

from app.models import LabSheetReport

_KEY_PATTERN = re.compile(r"AIza[0-9A-Za-z_-]{20,}")


def redact_secrets(text: str) -> str:
    return _KEY_PATTERN.sub("[REDACTED_API_KEY]", text)


class _ExerciseEnrichment(BaseModel):
    exercise_index: int = Field(description="0-based index of the exercise")
    problem_statement: str = Field(description="Clean, well-formatted problem statement extracted or refined from the lab sheet.")
    dataset_details: str = Field(description="Concise summary of the dataset, features, target variable, and preprocessing if observable.")
    methodology: str = Field(description="Concise step-by-step methodology describing what the Python implementation does.")
    results_summary: str = Field(description="Concise factual summary of the printed outputs and metrics observed in the notebook (NOT an inference).")


class _ReportEnrichment(BaseModel):
    lab_sheet_label: str = Field(description="Normalized label such as 'LAB SHEET 1'")
    experiment_title: str = Field(description="Uppercase concise title of the experiment, e.g. 'LOGISTIC REGRESSION'")
    aim: str = Field(description="Clear academic Aim statement (1-2 concise sentences or numbered points).")
    introduction: str = Field(description="Brief, accurate academic introduction explaining the ML concept/technique (1-2 paragraphs).")
    exercises: list[_ExerciseEnrichment] = Field(default_factory=list)


_MODEL_CANDIDATES = ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen")


def enhance_report_with_gemini(
    report: LabSheetReport,
    labsheet_raw_text: str,
    api_key: str | None = None,
    allow_server_key: bool = True,
) -> LabSheetReport:
    """Optionally enrich Aim, Introduction, Dataset Details, and Methodology using Gemini."""
    server_key = os.environ.get("GEMINI_API_KEY", "") if allow_server_key else ""
    resolved_key = (api_key or server_key).strip()
    if not resolved_key:
        raise ValueError("No Gemini API key provided. Enter your own key or configure GEMINI_API_KEY locally.")

    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=resolved_key,
        http_options=types.HttpOptions(
            timeout=20_000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )

    ex_summaries: list[str] = []
    for idx, ex in enumerate(report.exercises):
        code_snippets = "\n\n".join(
            f"[Cell {c.cell_index}]\n{c.source[:700]}"
            for c in ex.cells[:6]
            if c.include and c.source.strip()
        )
        out_snippets = "\n".join(
            o.text[:350]
            for c in ex.cells[:6]
            if c.include
            for o in c.outputs
            if o.include and o.kind in ("text", "error") and o.text.strip()
        )
        ex_summaries.append(
            f"=== Exercise Index {idx} ({ex.title}) ===\n"
            f"Existing Problem Statement: {ex.problem_statement}\n"
            f"Code:\n{code_snippets[:2200]}\n"
            f"Outputs:\n{out_snippets[:1000]}"
        )

    prompt = (
        "You are preparing an academic Machine Learning Lab Report following university guidelines.\n"
        "Using ONLY the uploaded lab sheet text and Jupyter notebook code/outputs below:\n"
        "1. Identify the Lab Sheet label (e.g., 'LAB SHEET 1') and Experiment Title (uppercase).\n"
        "2. Write a clear, concise Aim.\n"
        "3. Write a concise academic Introduction (1-2 short paragraphs) explaining the ML concepts/techniques.\n"
        "4. For each exercise index, provide a clean problem_statement, dataset_details, methodology (brief steps matching the code), and factual results_summary (metrics observed in outputs).\n"
        "5. Do NOT invent metrics not present in the outputs. Do NOT write any Inference or Conclusion section (the student writes Inference by hand).\n\n"
        f"--- LAB SHEET EXCERPT ---\n{labsheet_raw_text[:4000]}\n\n"
        "--- NOTEBOOK EXERCISES ---\n" + "\n\n".join(ex_summaries)
    )

    last_err: Exception | None = None
    interaction = None
    for model_name in _MODEL_CANDIDATES:
        try:
            kwargs: dict[str, object] = {
                "model": model_name,
                "input": prompt,
                "store": False,
                "response_format": {
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": _ReportEnrichment.model_json_schema(),
                },
            }
            if model_name != "gemini-3.5-flash-lite":
                kwargs["generation_config"] = {"thinking_level": "low"}
            interaction = client.interactions.create(**kwargs)
            break
        except Exception as exc:
            last_err = exc
            continue

    if interaction is None:
        raise RuntimeError(redact_secrets(f"All Gemini models failed: {last_err}"))

    enriched = _ReportEnrichment.model_validate_json(interaction.output_text)

    if enriched.lab_sheet_label.strip():
        report.lab_sheet_label = enriched.lab_sheet_label.strip().upper()
    if enriched.experiment_title.strip():
        report.experiment_title = enriched.experiment_title.strip().upper()
    if enriched.aim.strip():
        report.aim = enriched.aim.strip()
    if enriched.introduction.strip():
        report.introduction = enriched.introduction.strip()

    by_idx = {item.exercise_index: item for item in enriched.exercises}
    for idx, ex in enumerate(report.exercises):
        item = by_idx.get(idx)
        if not item:
            continue
        if item.problem_statement.strip():
            ex.problem_statement = item.problem_statement.strip()
        if item.dataset_details.strip():
            ex.dataset_details = item.dataset_details.strip()
        if item.methodology.strip():
            ex.methodology = item.methodology.strip()
        if item.results_summary.strip():
            ex.results_summary = item.results_summary.strip()

    return report
