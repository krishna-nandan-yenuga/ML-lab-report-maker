from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.latex.compiler import compile_latex_to_pdf
from app.latex.generator import write_latex_file
from app.main import app
from app.models import LabRecordProject, ReportSettings, StudentInfo
from app.parsers.ipynb_parser import build_report_from_inputs, parse_ipynb_file
from app.parsers.labsheet_parser import parse_labsheet_file


def _make_sample_png_b64() -> str:
    img = Image.new("RGBA", (320, 180), (255, 255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 300, 160], outline=(30, 64, 175), width=3)
    draw.line([30, 140, 120, 80, 210, 100, 290, 40], fill=(220, 38, 38), width=3)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_sample_labsheet_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    text = (
        "LAB SHEET 2\n"
        "DECISION TREE CLASSIFICATION\n\n"
        "Aim:\n"
        "1. To build and evaluate a Decision Tree classifier on a tabular dataset.\n"
        "2. To visualize decision boundaries and confusion matrix metrics.\n\n"
        "Exercise 1\n"
        "Load the synthetic wine quality dataset, split into train and test sets (80:20), "
        "train a DecisionTreeClassifier with max_depth=4, and report accuracy and confusion matrix.\n\n"
        "Exercise 2\n"
        "Plot the feature importances and compare Gini vs Entropy impurity criteria.\n"
    )
    page.insert_textbox(pymupdf.Rect(50, 50, 545, 750), text, fontsize=11)
    doc.save(str(path))
    doc.close()


def _make_sample_ipynb(path: Path) -> None:
    png_b64 = _make_sample_png_b64()
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {},
        "cells": [
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": ["# Exercise 1: Train Decision Tree\n", "Using scikit-learn DecisionTreeClassifier."],
            },
            {
                "cell_type": "code",
                "execution_count": 1,
                "metadata": {},
                "outputs": [
                    {
                        "name": "stdout",
                        "output_type": "stream",
                        "text": [
                            "Dataset shape: (178, 13)\n",
                            "Accuracy = 0.9444 – Gini criterion\n",
                            "Precision ≥ 0.94, Recall ≤ 0.96\n",
                        ],
                    },
                    {
                        "data": {
                            "text/html": [
                                "<table><thead><tr><th>Metric</th><th>Class 0</th><th>Class 1</th></tr></thead>"
                                "<tbody><tr><td>Precision</td><td>0.95</td><td>0.94</td></tr>"
                                "<tr><td>Recall</td><td>0.96</td><td>0.93</td></tr></tbody></table>"
                            ],
                            "text/plain": ["Metric Table"],
                        },
                        "execution_count": 1,
                        "metadata": {},
                        "output_type": "execute_result",
                    },
                ],
                "source": [
                    "import numpy as np\n",
                    "from sklearn.datasets import load_wine\n",
                    "from sklearn.tree import DecisionTreeClassifier\n",
                    "from sklearn.model_selection import train_test_split\n",
                    "from sklearn.metrics import accuracy_score\n\n",
                    "X, y = load_wine(return_X_y=True)\n",
                    "X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42)\n",
                    "clf = DecisionTreeClassifier(max_depth=4, random_state=42)\n",
                    "clf.fit(X_tr, y_tr)\n",
                    "print('Accuracy:', round(accuracy_score(y_te, clf.predict(X_te)), 4))\n",
                ],
            },
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": ["## Exercise 2: Feature Importance Plot"],
            },
            {
                "cell_type": "code",
                "execution_count": 2,
                "metadata": {},
                "outputs": [
                    {
                        "data": {
                            "image/png": png_b64,
                            "text/plain": ["<Figure size 640x480 with 1 Axes>"],
                        },
                        "metadata": {},
                        "output_type": "display_data",
                    },
                    {
                        "name": "stdout",
                        "output_type": "stream",
                        "text": [
                            "Feature 0 importance: 0.312\n",
                            "Feature 1 importance: 0.248\n",
                            "Feature 2 importance: 0.195\n",
                            "Gini accuracy: 0.9444\n",
                            "Entropy accuracy: 0.9722\n",
                        ],
                    },
                ],
                "source": [
                    "import matplotlib.pyplot as plt\n",
                    "# Plot dummy feature importance curve\n",
                    "plt.figure(figsize=(6, 4))\n",
                    "plt.plot([0, 1, 2, 3], [0.31, 0.25, 0.20, 0.12])\n",
                    "plt.title('Feature Importances')\n",
                    "plt.show()\n"
                    + "\n".join(f"print('Validation check line {i}: ok')" for i in range(1, 22)),
                ],
            },
        ],
    }
    path.write_text(json.dumps(nb), encoding="utf-8")


def test_parse_and_compile_pdf_guidelines(tmp_path: Path) -> None:
    ls_pdf = tmp_path / "labsheet2.pdf"
    nb_path = tmp_path / "exp2.ipynb"
    _make_sample_labsheet_pdf(ls_pdf)
    _make_sample_ipynb(nb_path)

    parsed_ls = parse_labsheet_file(ls_pdf)
    assert parsed_ls.lab_sheet_label == "LAB SHEET 2"
    assert "DECISION TREE" in parsed_ls.experiment_title
    assert len(parsed_ls.exercises) == 2

    fig_dir = tmp_path / "figures"
    cells, md = parse_ipynb_file(nb_path, figures_dir=fig_dir, prefix="nb1")
    assert len(cells) == 2
    assert any(o.kind == "table" for o in cells[0].outputs)
    assert any(o.kind == "image" for o in cells[1].outputs)

    report = build_report_from_inputs(parsed_ls, [("exp2.ipynb", cells, md)])
    project = LabRecordProject(
        student=StudentInfo(
            name="AARAV MENON",
            roll_number="TEST.ROLL.001",
            date_of_submission="15/12/2026",
        ),
        settings=ReportSettings(
            department="Department of ECE",
            course_title="23ECE285 -- Machine Learning Lab",
            starting_page=5,
            inference_style="ruled",
            inference_space_cm=9.0,
        ),
        reports=[report],
    )

    write_latex_file(project, tmp_path / "report.tex")
    res = compile_latex_to_pdf(tmp_path, "report.tex")
    assert res.success, f"LaTeX error: {res.error_message}\n{res.log_excerpt}"
    assert res.pdf_path and res.pdf_path.exists()
    assert res.page_count >= 2
    assert len(res.page_images) == res.page_count

    doc = pymupdf.open(str(res.pdf_path))
    p1_text = doc[0].get_text("text")
    p2_text = doc[1].get_text("text")
    full_text = "\n".join(p.get_text("text") for p in doc)
    doc.close()

    # Guideline 1: Header on every page
    assert "Department of ECE" in p1_text
    assert "23ECE285" in p1_text
    assert "Department of ECE" in p2_text
    assert "23ECE285" in p2_text

    # Guideline 2 & 3: Title & student details on page 1
    assert "LAB SHEET 2" in p1_text
    assert "DECISION TREE CLASSIFICATION" in p1_text
    assert "AARAV MENON" in p1_text
    assert "TEST.ROLL.001" in p1_text
    assert "15/12/2026" in p1_text

    # Guideline 8 & 9: Sequential page numbering starting at 5; page 2+ has Name & Roll No in footer
    assert "5" in p1_text
    assert "6" in p2_text
    assert "AARAV MENON" in p2_text
    assert "TEST.ROLL.001" in p2_text

    # Guideline 7: Inference heading exists
    assert "Inference" in full_text


def test_fastapi_upload_parse_compile_flow(tmp_path: Path) -> None:
    ls_pdf = tmp_path / "labsheet2.pdf"
    nb_path = tmp_path / "exp2.ipynb"
    _make_sample_labsheet_pdf(ls_pdf)
    _make_sample_ipynb(nb_path)

    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["pdflatex"] is True

    prof = client.get("/api/profile")
    assert prof.status_code == 200
    assert "name" in prof.json() and "roll_number" in prof.json()

    with ls_pdf.open("rb") as f_ls, nb_path.open("rb") as f_nb:
        parse_resp = client.post(
            "/api/parse",
            data={
                "student_name": "PRIYA NAIR",
                "roll_number": "TEST.ROLL.042",
                "date_of_submission": "15/12/2026",
                "starting_page": "3",
                "inference_style": "blank",
            },
            files=[
                ("labsheet", ("labsheet2.pdf", f_ls, "application/pdf")),
                ("notebooks", ("exp2.ipynb", f_nb, "application/x-ipynb+json")),
            ],
        )
    assert parse_resp.status_code == 200, parse_resp.text
    parsed = parse_resp.json()
    job_id = parsed["job_id"]
    project = parsed["project"]

    compile_resp = client.post("/api/compile", json=project)
    assert compile_resp.status_code == 200, compile_resp.text
    cdata = compile_resp.json()
    assert cdata["success"] is True
    assert cdata["page_count"] >= 2

    pdf_resp = client.get(cdata["pdf_url"])
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    tex_resp = client.get(cdata["tex_url"])
    assert tex_resp.status_code == 200
    assert "\\begin{document}" in tex_resp.text

    zip_resp = client.get(cdata["zip_url"])
    assert zip_resp.status_code == 200
    assert zip_resp.content.startswith(b"PK")

    # Verify page 1 of compiled API PDF starts at page 3
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    p1 = doc[0].get_text("text")
    p2 = doc[1].get_text("text")
    doc.close()
    assert "PRIYA NAIR" in p1
    assert "TEST.ROLL.042" in p1
    assert "3" in p1
    assert "4" in p2
    assert "PRIYA NAIR" in p2
    assert "TEST.ROLL.042" in p2


def test_security_hardening(tmp_path: Path, monkeypatch) -> None:
    from app.latex.generator import generate_latex_document
    from app.models import CodeCellData, ExerciseItem, LabSheetReport, OutputItem
    from app.parsers.ai_enhancer import redact_secrets

    # 1. Secret redaction
    leaked = "Request failed with key AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz123456"
    assert "AIza" not in redact_secrets(leaked)

    # 2. Image filename injection blocked in LaTeX generator
    proj = LabRecordProject(
        student=StudentInfo(name="Test User", roll_number="ROLL.001"),
        reports=[
            LabSheetReport(
                exercises=[
                    ExerciseItem(
                        cells=[
                            CodeCellData(
                                cell_index=1,
                                source="print(1)",
                                outputs=[
                                    OutputItem(
                                        kind="image",
                                        image_filename="../.env}\\input{/etc/passwd}",
                                    )
                                ],
                            )
                        ]
                    )
                ]
            )
        ],
    )
    tex = generate_latex_document(proj)
    assert "/etc/passwd" not in tex
    assert "\\input" not in tex

    # 3. Raw TeX endpoint disabled by default & blocks dangerous commands when enabled
    client = TestClient(app)
    monkeypatch.delenv("ALLOW_RAW_TEX", raising=False)
    r_disabled = client.post(
        "/api/compile-raw-tex",
        json={"job_id": "testjob1234", "tex_source": "\\documentclass{article}\\begin{document}hi\\end{document}"},
    )
    assert r_disabled.status_code == 403

    monkeypatch.setenv("ALLOW_RAW_TEX", "true")
    r_inject = client.post(
        "/api/compile-raw-tex",
        json={"job_id": "testjob1234", "tex_source": "\\documentclass{article}\\begin{document}\\input{../../.env}\\end{document}"},
    )
    assert r_inject.status_code == 400

    # 4. Server profile write disabled by default on public server
    monkeypatch.delenv("ENABLE_SERVER_PROFILE_WRITE", raising=False)
    r_prof = client.post("/api/profile", json={"name": "Other User", "roll_number": "ROLL.999"})
    assert r_prof.status_code == 200
    assert r_prof.json()["saved_server"] is False
