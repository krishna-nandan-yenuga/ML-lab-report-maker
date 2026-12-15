from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from PIL import Image

from app.models import (
    CodeCellData,
    ExerciseItem,
    LabSheetReport,
    OutputItem,
    TableData,
)
from app.parsers.labsheet_parser import ParsedLabSheet

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]|\x1b\][^\x07]*\x07")
_EX_HINT_RE = re.compile(
    r"(?:^|\n)\s*(?:#+\s*)?(?:Exercise|Problem|Question|Task|Part|Q\.?)\s*[-:#]?\s*(\d+)\b",
    re.IGNORECASE,
)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _join_source(src: Any) -> str:
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    if isinstance(src, str):
        return src
    return ""


def _parse_html_table(html_str: str) -> TableData | None:
    soup = BeautifulSoup(html_str, "html.parser")
    table = soup.find("table")
    if not table:
        return None

    headers: list[str] = []
    rows: list[list[str]] = []

    thead = table.find("thead")
    if thead:
        header_trs = thead.find_all("tr")
        if header_trs:
            last_tr = header_trs[-1]
            headers = [cell.get_text(" ", strip=True) for cell in last_tr.find_all(["th", "td"])]

    tbody = table.find("tbody") or table
    for tr in tbody.find_all("tr"):
        if thead and tr.parent == thead:
            continue
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])]
        if not cells:
            continue
        if not headers and tr.find("th") and not rows:
            headers = cells
        else:
            rows.append(cells)

    if not rows and not headers:
        return None

    col_count = max([len(headers)] + [len(r) for r in rows] + [0])
    if col_count == 0 or col_count > 12 or len(rows) > 45:
        return None

    # Normalize column widths
    if headers and len(headers) < col_count:
        headers = [""] * (col_count - len(headers)) + headers
    norm_rows = []
    for r in rows:
        if len(r) < col_count:
            r = r + [""] * (col_count - len(r))
        norm_rows.append(r[:col_count])

    return TableData(headers=headers[:col_count], rows=norm_rows)


def _save_base64_image(b64_data: str, out_path: Path) -> bool:
    try:
        raw = base64.b64decode(b64_data)
        with Image.open(io.BytesIO(raw)) as img:
            # Convert palette/RGBA to clean RGB on white background for safe pdflatex inclusion
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[3])
                bg.save(out_path, format="PNG")
            else:
                img.convert("RGB").save(out_path, format="PNG")
        return True
    except Exception:
        return False


def parse_ipynb_file(
    ipynb_path: Path,
    figures_dir: Path,
    prefix: str = "nb1",
    url_prefix: str = "",
) -> tuple[list[CodeCellData], list[str]]:
    """Parse an .ipynb file into CodeCellData list and collected markdown notes."""
    figures_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(ipynb_path.read_text(encoding="utf-8", errors="replace"))

    raw_cells: list[dict[str, Any]] = data.get("cells", [])
    if not raw_cells and "worksheets" in data:
        ws = data["worksheets"]
        if ws and isinstance(ws, list):
            raw_cells = ws[0].get("cells", [])

    parsed_cells: list[CodeCellData] = []
    markdown_notes: list[str] = []
    pending_markdown: list[str] = []
    img_counter = 0

    for idx, cell in enumerate(raw_cells):
        cell_type = cell.get("cell_type", "")
        source = _join_source(cell.get("source") or cell.get("input") or "").strip()

        if cell_type == "markdown":
            if source:
                markdown_notes.append(source)
                pending_markdown.append(source)
            continue

        if cell_type != "code":
            continue

        if not source and not cell.get("outputs"):
            continue

        outputs: list[OutputItem] = []
        stream_buffer: list[str] = []

        def flush_stream() -> None:
            if stream_buffer:
                joined = strip_ansi("".join(stream_buffer)).strip("\n")
                if joined.strip():
                    outputs.append(OutputItem(kind="text", text=joined))
                stream_buffer.clear()

        for out in cell.get("outputs", []):
            otype = out.get("output_type", "")
            if otype == "stream":
                stream_buffer.append(_join_source(out.get("text", "")))
                continue

            flush_stream()

            if otype in ("execute_result", "display_data"):
                odata: dict[str, Any] = out.get("data", {})
                has_image = False

                for mime in ("image/png", "image/jpeg"):
                    if mime in odata:
                        b64 = _join_source(odata[mime]).strip()
                        img_counter += 1
                        fname = f"{prefix}_cell{idx}_fig{img_counter}.png"
                        out_file = figures_dir / fname
                        if _save_base64_image(b64, out_file):
                            has_image = True
                            outputs.append(
                                OutputItem(
                                    kind="image",
                                    image_filename=fname,
                                    image_url=f"{url_prefix}/{fname}" if url_prefix else fname,
                                    caption=f"Output plot (Cell {len(parsed_cells) + 1})",
                                )
                            )
                        break

                if has_image:
                    # Skip noisy matplotlib object repr text when image is present
                    plain = _join_source(odata.get("text/plain", "")).strip()
                    if plain and not re.match(r"^<(?:Figure|Axes|matplotlib\.|seaborn\.|Text\b)", plain):
                        if not re.match(r"^\[.*<.*>.*\]$", plain, re.S):
                            outputs.append(OutputItem(kind="text", text=strip_ansi(plain)))
                    continue

                if "text/html" in odata:
                    html_str = _join_source(odata["text/html"])
                    tbl = _parse_html_table(html_str)
                    if tbl is not None:
                        outputs.append(OutputItem(kind="table", table=tbl))
                        continue

                if "text/plain" in odata:
                    plain = strip_ansi(_join_source(odata["text/plain"])).strip("\n")
                    if plain.strip():
                        outputs.append(OutputItem(kind="text", text=plain))

            elif otype == "error":
                tb = out.get("traceback", [])
                err_text = strip_ansi("\n".join(tb) if tb else f"{out.get('ename', 'Error')}: {out.get('evalue', '')}")
                outputs.append(OutputItem(kind="error", text=err_text.strip()))

        flush_stream()

        md_ctx = "\n\n".join(pending_markdown).strip()
        pending_markdown.clear()

        parsed_cells.append(
            CodeCellData(
                cell_index=len(parsed_cells) + 1,
                source=source,
                markdown_context=md_ctx,
                outputs=outputs,
                include=True,
            )
        )

    return parsed_cells, markdown_notes


_ML_CONCEPTS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"LogisticRegression|logistic\s+regression", re.I),
        "Logistic Regression",
        "Logistic Regression is a supervised machine learning classification algorithm that models the probability of a binary or multi-class outcome by applying the sigmoid (logistic) function to a linear combination of input features. Model parameters are estimated via maximum likelihood optimization (minimizing log-loss / cross-entropy), and classification performance is commonly evaluated using accuracy, precision, recall, F1-score, confusion matrices, and ROC-AUC.",
    ),
    (
        re.compile(r"LinearRegression|Ridge|Lasso|linear\s+regression", re.I),
        "Linear Regression",
        "Linear Regression is a supervised learning technique used to model the linear relationship between a continuous target variable and one or more predictor features. Parameters are typically learned by minimizing the residual sum of squares (Ordinary Least Squares) or regularized objectives (Ridge/Lasso), and evaluated with metrics such as MSE, RMSE, MAE, and R-squared.",
    ),
    (
        re.compile(r"DecisionTree|DecisionTreeClassifier|DecisionTreeRegressor", re.I),
        "Decision Tree",
        "A Decision Tree is a non-parametric supervised learning algorithm used for classification and regression that recursively partitions the feature space based on impurity reduction criteria such as Gini impurity or Information Gain (entropy).",
    ),
    (
        re.compile(r"RandomForest|GradientBoosting|XGB|AdaBoost|ExtraTrees", re.I),
        "Ensemble Learning",
        "Ensemble learning combines predictions from multiple base learners (such as decision trees) via bagging or boosting to reduce variance, mitigate overfitting, and achieve stronger generalization performance.",
    ),
    (
        re.compile(r"SVC|SVR|svm\b|Support\s+Vector", re.I),
        "Support Vector Machines",
        "Support Vector Machines (SVM) find an optimal separating hyperplane that maximizes the margin between classes in the original or kernel-induced higher-dimensional feature space.",
    ),
    (
        re.compile(r"KNeighbors|KNN\b|k-nearest", re.I),
        "K-Nearest Neighbors (KNN)",
        "K-Nearest Neighbors (KNN) is an instance-based, non-parametric supervised algorithm that predicts the label or value of a query point from the majority vote or average of its k closest neighbors in feature space.",
    ),
    (
        re.compile(r"KMeans|DBSCAN|Agglomerative|clustering", re.I),
        "Clustering",
        "Unsupervised clustering algorithms partition unlabeled observations into cohesive groups based on distance or density similarity, enabling exploratory pattern discovery without ground-truth labels.",
    ),
    (
        re.compile(r"PCA\b|Principal\s+Component", re.I),
        "Principal Component Analysis (PCA)",
        "Principal Component Analysis (PCA) is an unsupervised dimensionality reduction technique that projects correlated features onto orthogonal principal components ordered by explained variance.",
    ),
    (
        re.compile(r"NaiveBayes|GaussianNB|MultinomialNB|naive\s+bayes", re.I),
        "Naive Bayes",
        "Naive Bayes classifiers apply Bayes' theorem under the conditional independence assumption between features given the class label, yielding fast probabilistic classification.",
    ),
    (
        re.compile(r"MLPClassifier|Sequential|keras|torch\.nn|neural\s+network", re.I),
        "Neural Networks",
        "Artificial Neural Networks learn hierarchical non-linear feature representations through layered affine transformations and activation functions trained via backpropagation and gradient descent.",
    ),
]


def infer_metadata_from_cells(
    cells: list[CodeCellData],
    markdown_notes: list[str],
) -> tuple[str, str, str]:
    """Return heuristic (title, aim, introduction) if missing from labsheet."""
    corpus = "\n".join([c.source for c in cells] + markdown_notes)
    detected_names: list[str] = []
    intros: list[str] = []

    for pat, name, desc in _ML_CONCEPTS:
        if pat.search(corpus):
            detected_names.append(name)
            intros.append(desc)

    title = detected_names[0].upper() if detected_names else "MACHINE LEARNING EXPERIMENT"
    if detected_names:
        aim = f"To implement and evaluate {', '.join(detected_names[:2])} on the given dataset using Python and scikit-learn / scientific computing libraries."
    else:
        aim = "To implement, execute, and evaluate the machine learning workflow specified in the lab sheet."

    intro = "\n\n".join(intros[:2]) if intros else (
        "This experiment explores data preprocessing, exploratory data analysis, model training, "
        "and quantitative performance evaluation using Python machine learning libraries."
    )
    return title, aim, intro


def infer_dataset_details(cells: list[CodeCellData]) -> str:
    """Detect dataset filenames or standard datasets referenced in code cells."""
    corpus = "\n".join(c.source for c in cells)
    matches = re.findall(r"""['"]([^'"\n]+\.(?:csv|xlsx|xls|json|parquet|tsv|data))['"]""", corpus, re.I)
    unique = []
    for m in matches:
        fname = Path(m.replace("\\", "/")).name
        if fname not in unique:
            unique.append(fname)
    if unique:
        return f"Tabular dataset file(s) loaded in the notebook: {', '.join(unique)}."
    if re.search(r"mnist\.load_data|datasets\.mnist", corpus, re.I):
        return "MNIST handwritten digits image dataset (28x28 grayscale images across 10 digit classes)."
    if re.search(r"wfdb\.rdrecord|mitdb", corpus, re.I):
        return "MIT-BIH Arrhythmia ECG signal recording loaded via wfdb."
    if re.search(r"load_iris|load_breast_cancer|load_digits|load_wine|fetch_california|make_classification", corpus):
        return "Built-in scikit-learn / synthetic dataset loaded programmatically."
    return ""


def infer_methodology(cells: list[CodeCellData]) -> str:
    """Summarize key preprocessing/modeling steps observed in notebook code."""
    corpus = "\n".join(c.source for c in cells)
    steps: list[str] = []
    if re.search(r"isnull|isna|duplicated|dropna|SimpleImputer", corpus):
        steps.append("inspected missing values and duplicate records")
    if re.search(r"boxplot|zscore|quantile|IQR", corpus, re.I):
        steps.append("analyzed distributions and handled outliers")
    if re.search(r"LabelEncoder|OneHotEncoder|OrdinalEncoder", corpus):
        steps.append("encoded categorical attributes")
    if re.search(r"StandardScaler|MinMaxScaler|RobustScaler|/\s*255", corpus):
        steps.append("normalized/standardized feature values")
    if re.search(r"RandomRotation|RandomZoom|ImageDataGenerator|GaussianBlur|medianBlur", corpus):
        steps.append("applied image denoising and label-preserving augmentation")
    if re.search(r"butter|sosfiltfilt|filtfilt|iirnotch|detrend", corpus):
        steps.append("applied digital filtering, notch noise removal, and baseline wander correction")
    if re.search(r"train_test_split|StratifiedKFold|KFold", corpus):
        steps.append("partitioned data into training and testing subsets")
    if re.search(r"LogisticRegression|DecisionTree|RandomForest|SVC|KNeighbors|KMeans|PCA", corpus):
        steps.append("trained and evaluated machine learning model(s)")
    if not steps:
        return ""
    return "Implemented Python pipeline that " + ", ".join(steps) + "."


def build_report_from_inputs(
    parsed_labsheet: ParsedLabSheet | None,
    notebook_bundles: list[tuple[str, list[CodeCellData], list[str]]],
) -> LabSheetReport:
    """Combine an optional parsed labsheet and 1+ parsed notebooks into a LabSheetReport."""
    all_cells: list[CodeCellData] = []
    all_md: list[str] = []
    for _, cells, md in notebook_bundles:
        all_cells.extend(cells)
        all_md.extend(md)

    inf_title, inf_aim, inf_intro = infer_metadata_from_cells(all_cells, all_md)
    inf_dataset = infer_dataset_details(all_cells)

    label = parsed_labsheet.lab_sheet_label if parsed_labsheet else "LAB SHEET 1"
    exp_title = (
        parsed_labsheet.experiment_title
        if parsed_labsheet and parsed_labsheet.experiment_title != "MACHINE LEARNING EXPERIMENT"
        else inf_title
    )
    aim = parsed_labsheet.aim if (parsed_labsheet and parsed_labsheet.aim) else inf_aim
    intro = parsed_labsheet.introduction if (parsed_labsheet and parsed_labsheet.introduction) else inf_intro

    # Map cells to exercises
    ls_exercises = parsed_labsheet.exercises if parsed_labsheet else []

    exercises: list[ExerciseItem] = []

    if len(notebook_bundles) > 1:
        # Map each uploaded .ipynb file to its own Exercise section
        for idx, (nb_name, cells, _) in enumerate(notebook_bundles, start=1):
            matched_ex = ls_exercises[idx - 1] if idx <= len(ls_exercises) else None
            ex_title = matched_ex.title if matched_ex else f"Exercise {idx}"
            ex_stmt = (
                matched_ex.problem_statement
                if matched_ex
                else f"Data exploration, preprocessing, and analysis implemented in {nb_name}."
            )
            ex_ds = (
                (matched_ex.dataset_details if matched_ex else "")
                or infer_dataset_details(cells)
                or (parsed_labsheet.dataset_details if (parsed_labsheet and idx == 1) else "")
            )
            exercises.append(
                ExerciseItem(
                    title=ex_title,
                    problem_statement=ex_stmt,
                    dataset_details=ex_ds,
                    methodology=infer_methodology(cells),
                    cells=cells,
                )
            )
    else:
        # Check if cells have explicit Exercise N hints in markdown or top comments
        grouped: dict[int, list[CodeCellData]] = {}
        current_ex_num = 1
        found_explicit_markers = False

        for cell in all_cells:
            hint_text = cell.markdown_context + "\n" + "\n".join(cell.source.splitlines()[:4])
            m = _EX_HINT_RE.search(hint_text)
            if m:
                current_ex_num = int(m.group(1))
                found_explicit_markers = True
            grouped.setdefault(current_ex_num, []).append(cell)

        if found_explicit_markers and len(grouped) > 1:
            ex_by_num: dict[int, str] = {}
            for i, ex in enumerate(ls_exercises, start=1):
                m_num = re.search(r"\d+", ex.title)
                key = int(m_num.group(0)) if m_num else i
                ex_by_num[key] = ex.problem_statement

            for ex_num in sorted(grouped.keys()):
                cells_grp = grouped[ex_num]
                exercises.append(
                    ExerciseItem(
                        title=f"Exercise {ex_num}",
                        problem_statement=ex_by_num.get(ex_num, ""),
                        dataset_details=(parsed_labsheet.dataset_details if parsed_labsheet else "") or infer_dataset_details(cells_grp),
                        cells=cells_grp,
                    )
                )
        elif ls_exercises:
            # Put all cells in Exercise 1 and keep any extra exercise prompts cleanly listed
            for idx, ex in enumerate(ls_exercises):
                exercises.append(
                    ExerciseItem(
                        title=ex.title,
                        problem_statement=ex.problem_statement,
                        dataset_details=ex.dataset_details or (parsed_labsheet.dataset_details if (parsed_labsheet and idx == 0) else (inf_dataset if idx == 0 else "")),
                        cells=all_cells if idx == 0 else [],
                    )
                )
        else:
            exercises.append(
                ExerciseItem(
                    title="Exercise 1",
                    problem_statement="",
                    dataset_details=(parsed_labsheet.dataset_details if parsed_labsheet else "") or inf_dataset,
                    cells=all_cells,
                )
            )

    # Re-index cells sequentially for display clarity
    seq = 1
    for ex in exercises:
        for cell in ex.cells:
            cell.cell_index = seq
            seq += 1

    return LabSheetReport(
        lab_sheet_label=label,
        experiment_title=exp_title,
        aim=aim,
        introduction=intro,
        exercises=exercises,
        include_inference=True,
    )
