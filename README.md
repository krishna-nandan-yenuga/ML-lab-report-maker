# ML Lab Report Maker (LaTeX)

Web app & CLI to convert **Lab Sheet files** (`.pdf`, `.docx`, `.txt`, `.md`) and **Jupyter Notebooks** (`.ipynb`) into publication-grade **LaTeX PDF lab reports** matching university department guidelines.

## Features
- **Per-User Student Profiles**: Anyone opening the web app can create, switch, edit, and delete their own student profiles (Name, Roll Number, Department, Course Title, Inference style) privately in their browser (`localStorage`).
- **Every-Page Header**: Configurable top-left (`Department of ECE`) and top-right (`23ECE285 – Machine Learning Lab`) header on every page.
- **Page 1 Layout**: Centered Lab Sheet Number & Experiment Title, Student Name, Date of Submission, and Roll Number above a divider rule, with only the centered page number in the Page 1 footer.
- **Page 2+ Footer**: Student Name (left), sequential Page Number (center), and Roll Number (right).
- **Sequential Page Numbering**: Set any `Starting Page #` (e.g., `5`) or append multiple Lab Sheets into one continuous PDF record.
- **Full `.ipynb` Extraction**: Extracts Python code cells into shaded `listings` blocks, stdout/text outputs, pandas HTML tables (`booktabs`), and matplotlib/seaborn plots (`\includegraphics`).
- **Handwritten Inference Space**: Leaves clean blank space (`blank`, `ruled`, or `boxed`) at the end of each Lab Sheet — never typed.
- **Works Offline Without Any API Key**: Fast local parsing + LaTeX compilation takes ~3–5 seconds with zero external API calls. Optionally, users can check Gemini AI enhancement using their own Gemini API key.

---

## Quick Start (Local Setup)

### Prerequisites
- Python 3.11+ and [`uv`](https://docs.astral.sh/uv/)
- LaTeX (`pdflatex`) and `pdftoppm` (`poppler-utils`)

### 1. Clone & Install
```bash
git clone <your-repo-url>
cd "ML Lab report maker"
uv sync
```

### 2. Optional Local Profile & AI Key
Neither file is required — you can manage profiles directly in the browser UI:
```bash
cp profile.example.json profile.json   # Optional CLI / first-visit defaults
cp .env.example .env                   # Optional Gemini AI key & server flags
```

### 3. Run the Web App
```bash
./run.sh
```
Open the URL printed in your terminal (default `http://127.0.0.1:8000`).

### 4. Run via CLI
```bash
uv run python cli.py \
  --labsheet path/to/labsheet.pdf \
  --ipynb path/to/notebook1.ipynb path/to/notebook2.ipynb \
  --name "Your Full Name" \
  --roll "YOUR.ROLL.NO" \
  --date "15/12/2026" \
  --start-page 1 \
  --output report.pdf
```

---

## How API Keys & Security Work

- **Your `.env` and `profile.json` are gitignored**: Pushing this repository to GitHub will **not** publish your `GEMINI_API_KEY`, your personal `profile.json`, generated PDFs, or `.jobs/`.
- **Running locally vs. hosting publicly**:
  - **Local (`127.0.0.1`)**: Only you have access to the server and your `.env`.
  - **Public deployment (shared URL)**:
    - Your `GEMINI_API_KEY` is never exposed to browsers, HTML/JS, subprocesses (`pdflatex`), or error logs (`AIza...` tokens are automatically redacted).
    - Set `ALLOW_SERVER_GEMINI_KEY=false` in the server environment so visitors cannot spend your API quota — each user who wants optional AI enhancement enters their own Gemini API key in the UI, while everyone else can use the fast local builder with no API key at all.
    - Keep `ALLOW_RAW_TEX=false` (default) and `ENABLE_SERVER_PROFILE_WRITE=false` (default) so users cannot run arbitrary LaTeX file-read commands or overwrite shared server files.
- **TeX & Upload Hardening**:
  - `pdflatex` always runs with `-no-shell-escape`, `openin_any=p`, `openout_any=p`, and a stripped environment without server secrets.
  - All prose fields are escaped and figure filenames are strictly validated (`[a-zA-Z0-9._-]+`).
  - Uploads are size-bounded (`20 MB` per file, max `12` notebooks per request).
