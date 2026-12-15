(() => {
  const $ = (id) => document.getElementById(id);

  const PROFILES_KEY = "ml_lab_report_profiles_v1";
  const ACTIVE_PROFILE_KEY = "ml_lab_report_active_profile_v1";

  let currentProject = null;
  let lastDownloadFilename = "lab_report.pdf";
  let selectedLabsheet = null;
  let selectedNotebooks = [];
  let busyTimer = null;
  let envGeminiReady = false;
  let allowRawTex = false;

  // Default date DD/MM/YYYY
  const now = new Date();
  const dd = String(now.getDate()).padStart(2, "0");
  const mm = String(now.getMonth() + 1).padStart(2, "0");
  const yyyy = now.getFullYear();
  $("dateSub").value = `${dd}/${mm}/${yyyy}`;

  // --- Per-browser multi-user profile management (localStorage) ---
  function loadSavedProfiles() {
    try {
      const raw = localStorage.getItem(PROFILES_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function saveProfilesList(list, activeId) {
    localStorage.setItem(PROFILES_KEY, JSON.stringify(list));
    if (activeId) {
      localStorage.setItem(ACTIVE_PROFILE_KEY, activeId);
    } else {
      localStorage.removeItem(ACTIVE_PROFILE_KEY);
    }
  }

  function applyProfileToForm(p) {
    $("studentName").value = p?.name || "";
    $("rollNumber").value = p?.roll_number || "";
    $("department").value = p?.department || "Department of ECE";
    $("courseTitle").value = p?.course_title || "23ECE285 -- Machine Learning Lab";
    $("inferenceStyle").value = p?.inference_style || "blank";
    $("inferenceHeight").value = p?.inference_space_cm || 10;
  }

  function readFormProfile(existingId = null) {
    const name = $("studentName").value.trim();
    const roll = $("rollNumber").value.trim();
    return {
      id: existingId || `prof_${Date.now()}`,
      label: name && roll ? `${name} (${roll})` : (name || roll || "Unnamed Profile"),
      name,
      roll_number: roll,
      department: $("department").value.trim() || "Department of ECE",
      course_title: $("courseTitle").value.trim() || "23ECE285 -- Machine Learning Lab",
      inference_style: $("inferenceStyle").value,
      inference_space_cm: parseFloat($("inferenceHeight").value || "10"),
    };
  }

  function renderProfileDropdown() {
    const profiles = loadSavedProfiles();
    const activeId = localStorage.getItem(ACTIVE_PROFILE_KEY) || "";
    const sel = $("profileSelect");
    sel.innerHTML = "";

    const newOpt = document.createElement("option");
    newOpt.value = "";
    newOpt.textContent = profiles.length ? "-- Select or create profile --" : "-- No saved profiles yet (fill below & click Save) --";
    sel.appendChild(newOpt);

    profiles.forEach((p) => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.label;
      sel.appendChild(opt);
    });

    if (activeId && profiles.some((p) => p.id === activeId)) {
      sel.value = activeId;
      $("deleteProfileBtn").classList.remove("hidden");
    } else {
      sel.value = "";
      $("deleteProfileBtn").classList.add("hidden");
    }
  }

  async function initProfiles() {
    let profiles = loadSavedProfiles();
    if (profiles.length > 0) {
      const activeId = localStorage.getItem(ACTIVE_PROFILE_KEY) || profiles[0].id;
      const chosen = profiles.find((p) => p.id === activeId) || profiles[0];
      localStorage.setItem(ACTIVE_PROFILE_KEY, chosen.id);
      applyProfileToForm(chosen);
      renderProfileDropdown();
      return;
    }

    // First visit: check if local single-user profile.json is configured
    try {
      const resp = await fetch("/api/profile");
      if (resp.ok) {
        const p = await resp.json();
        if (p.name || p.roll_number) {
          const seeded = {
            id: "prof_default",
            label: p.name && p.roll_number ? `${p.name} (${p.roll_number})` : (p.name || p.roll_number),
            ...p,
          };
          saveProfilesList([seeded], seeded.id);
          applyProfileToForm(seeded);
          renderProfileDropdown();
          return;
        }
        applyProfileToForm(p);
      }
    } catch {
      // Ignore offline/default errors
    }
    renderProfileDropdown();
  }

  $("profileSelect").addEventListener("change", () => {
    const id = $("profileSelect").value;
    const profiles = loadSavedProfiles();
    if (!id) {
      localStorage.removeItem(ACTIVE_PROFILE_KEY);
      $("deleteProfileBtn").classList.add("hidden");
      return;
    }
    const found = profiles.find((p) => p.id === id);
    if (found) {
      localStorage.setItem(ACTIVE_PROFILE_KEY, found.id);
      applyProfileToForm(found);
      $("deleteProfileBtn").classList.remove("hidden");
    }
  });

  $("saveProfileBtn").addEventListener("click", async () => {
    const name = $("studentName").value.trim();
    const roll = $("rollNumber").value.trim();
    if (!name || !roll) {
      showStatus("Enter both Student Name and Roll Number before saving a profile.", "warn");
      return;
    }
    const profiles = loadSavedProfiles();
    const currentId = $("profileSelect").value || null;
    const updated = readFormProfile(currentId);
    const idx = profiles.findIndex((p) => p.id === updated.id);
    if (idx >= 0) {
      profiles[idx] = updated;
    } else {
      profiles.push(updated);
    }
    saveProfilesList(profiles, updated.id);
    renderProfileDropdown();

    // Optionally sync to server profile.json only if enabled on local server
    try {
      await fetch("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: updated.name,
          roll_number: updated.roll_number,
          department: updated.department,
          course_title: updated.course_title,
          inference_style: updated.inference_style,
          inference_space_cm: updated.inference_space_cm,
        }),
      });
    } catch {
      // Browser localStorage already persisted the profile
    }
    showStatus(`Saved profile '${updated.label}' in your browser.`, "success");
  });

  $("newProfileBtn").addEventListener("click", () => {
    localStorage.removeItem(ACTIVE_PROFILE_KEY);
    $("profileSelect").value = "";
    $("deleteProfileBtn").classList.add("hidden");
    $("studentName").value = "";
    $("rollNumber").value = "";
    $("studentName").focus();
    showStatus("Enter Name and Roll Number, then click Save to store your profile.", "info");
  });

  $("deleteProfileBtn").addEventListener("click", () => {
    const id = $("profileSelect").value;
    if (!id) return;
    const profiles = loadSavedProfiles().filter((p) => p.id !== id);
    const nextId = profiles.length ? profiles[0].id : null;
    saveProfilesList(profiles, nextId);
    applyProfileToForm(nextId ? profiles[0] : null);
    renderProfileDropdown();
    showStatus("Profile removed from this browser.", "info");
  });

  initProfiles();

  // Health check
  fetch("/api/health")
    .then((r) => r.json())
    .then((data) => {
      const badge = $("healthBadge");
      if (data.pdflatex) {
        badge.textContent = "LaTeX Ready";
        badge.className = "pill pill-ok";
      } else {
        badge.textContent = "pdflatex Missing";
        badge.className = "pill pill-err";
      }
      if (data.gemini_env_configured) {
        const aiBadge = $("aiEnvBadge");
        aiBadge.textContent = "Gemini AI Ready (.env)";
        aiBadge.className = "pill pill-ok";
      }
      allowRawTex = Boolean(data.allow_raw_tex);
      if (!allowRawTex) {
        $("compileRawTexBtn").title = "Disabled on multi-user server; use Report Content Editor or download .tex";
      }
      updateAiVisibility(data.gemini_env_configured);
    })
    .catch(() => {
      $("healthBadge").textContent = "Server Offline";
      $("healthBadge").className = "pill pill-err";
    });

  function updateAiVisibility(envReady) {
    if (typeof envReady === "boolean") envGeminiReady = envReady;
    const checked = $("useAi").checked;
    $("aiKeyWrap").classList.toggle("hidden", !checked || envGeminiReady);
  }
  $("useAi").addEventListener("change", () => updateAiVisibility());

  // Render uploaded file chips
  function formatSize(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  function renderFileLists() {
    const lsList = $("labsheetList");
    lsList.innerHTML = "";
    if (selectedLabsheet) {
      $("labsheetLabel").textContent = `1 file selected: ${selectedLabsheet.name}`;
      lsList.appendChild(
        makeChip(selectedLabsheet.name, selectedLabsheet.size, () => {
          selectedLabsheet = null;
          renderFileLists();
        })
      );
    } else {
      $("labsheetLabel").textContent = "Click or drop Lab Sheet file...";
    }

    const nbList = $("notebookList");
    nbList.innerHTML = "";
    if (selectedNotebooks.length > 0) {
      $("notebookLabel").textContent = `${selectedNotebooks.length} notebook(s) ready (click/drop to add more)`;
      selectedNotebooks.forEach((file, idx) => {
        nbList.appendChild(
          makeChip(file.name, file.size, () => {
            selectedNotebooks.splice(idx, 1);
            renderFileLists();
          })
        );
      });
    } else {
      $("notebookLabel").textContent = "Click or drop .ipynb file(s)...";
    }
  }

  function makeChip(name, size, onRemove) {
    const chip = document.createElement("span");
    chip.className = "file-chip";
    const text = document.createElement("span");
    text.className = "file-chip-name";
    text.textContent = `${name} (${formatSize(size)})`;
    text.title = name;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "file-chip-remove";
    btn.textContent = "×";
    btn.title = "Remove file";
    btn.onclick = onRemove;
    chip.appendChild(text);
    chip.appendChild(btn);
    return chip;
  }

  function handleLabsheetFiles(fileList) {
    const arr = Array.from(fileList || []);
    if (!arr.length) return;
    const f = arr[0];
    const ext = f.name.split(".").pop().toLowerCase();
    if (!["pdf", "docx", "txt", "md"].includes(ext)) {
      showStatus(`Unsupported lab sheet file '${f.name}'. Please choose PDF, DOCX, TXT, or MD.`, "error");
      return;
    }
    selectedLabsheet = f;
    hideStatus();
    renderFileLists();
  }

  function handleNotebookFiles(fileList) {
    const arr = Array.from(fileList || []);
    if (!arr.length) return;
    const invalid = arr.filter((f) => !f.name.toLowerCase().endsWith(".ipynb"));
    const valid = arr.filter((f) => f.name.toLowerCase().endsWith(".ipynb"));

    for (const f of valid) {
      const existingIdx = selectedNotebooks.findIndex((x) => x.name === f.name);
      if (existingIdx >= 0) {
        selectedNotebooks[existingIdx] = f;
      } else {
        selectedNotebooks.push(f);
      }
    }
    renderFileLists();

    if (invalid.length > 0) {
      showStatus(`Ignored non-.ipynb file(s): ${invalid.map((x) => x.name).join(", ")}`, "warn");
    } else {
      hideStatus();
    }
  }

  function wireDropzone(dropId, inputId, onFiles) {
    const drop = $(dropId);
    const input = $(inputId);

    input.addEventListener("change", () => {
      if (input.files && input.files.length) {
        onFiles(input.files);
      }
      input.value = "";
    });

    drop.addEventListener("dragover", (e) => {
      e.preventDefault();
      drop.classList.add("dragover");
    });
    drop.addEventListener("dragleave", () => drop.classList.remove("dragover"));
    drop.addEventListener("drop", (e) => {
      e.preventDefault();
      drop.classList.remove("dragover");
      if (e.dataTransfer.files && e.dataTransfer.files.length) {
        onFiles(e.dataTransfer.files);
      }
    });
  }

  wireDropzone("labsheetDrop", "labsheetInput", handleLabsheetFiles);
  wireDropzone("notebookDrop", "notebookInput", handleNotebookFiles);

  // Tabs
  function switchTab(tabName) {
    document.querySelectorAll(".tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tabName}`);
    });
  }

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Preview view toggle
  $("viewPagesBtn").addEventListener("click", () => {
    $("viewPagesBtn").classList.add("active");
    $("viewEmbedBtn").classList.remove("active");
    $("pageGallery").classList.remove("hidden");
    $("pdfIframe").classList.add("hidden");
  });
  $("viewEmbedBtn").addEventListener("click", () => {
    $("viewEmbedBtn").classList.add("active");
    $("viewPagesBtn").classList.remove("active");
    $("pageGallery").classList.add("hidden");
    $("pdfIframe").classList.remove("hidden");
  });

  function showStatus(msg, type = "info") {
    const el = $("statusBanner");
    el.textContent = msg;
    el.className = `status-banner ${type}`;
  }

  function hideStatus() {
    $("statusBanner").className = "status-banner hidden";
  }

  function syncSettingsIntoProject() {
    if (!currentProject) return;
    currentProject.student = {
      name: $("studentName").value.trim(),
      roll_number: $("rollNumber").value.trim(),
      date_of_submission: $("dateSub").value.trim(),
    };
    currentProject.settings = {
      ...currentProject.settings,
      department: $("department").value.trim() || "Department of ECE",
      course_title: $("courseTitle").value.trim() || "23ECE285 -- Machine Learning Lab",
      starting_page: Math.max(1, parseInt($("startPage").value || "1", 10)),
      inference_style: $("inferenceStyle").value,
      inference_space_cm: parseFloat($("inferenceHeight").value || "10"),
      include_code_line_numbers: $("lineNumbers").checked,
      code_theme: $("codeTheme").value,
    };
  }

  async function parseInputs({ append = false, autoCompile = true } = {}) {
    if (!selectedLabsheet && selectedNotebooks.length === 0) {
      showStatus("Please upload at least one Lab Sheet file or .ipynb notebook.", "error");
      return;
    }

    if (!$("studentName").value.trim() || !$("rollNumber").value.trim()) {
      showStatus("Please enter your Name of Student and Roll Number before generating.", "warn");
    } else {
      hideStatus();
    }

    const fd = new FormData();
    if (selectedLabsheet) {
      fd.append("labsheet", selectedLabsheet, selectedLabsheet.name);
    }
    for (const nb of selectedNotebooks) {
      fd.append("notebooks", nb, nb.name);
    }
    fd.append("student_name", $("studentName").value.trim());
    fd.append("roll_number", $("rollNumber").value.trim());
    fd.append("date_of_submission", $("dateSub").value.trim());
    fd.append("department", $("department").value.trim());
    fd.append("course_title", $("courseTitle").value.trim());
    fd.append("starting_page", $("startPage").value || "1");
    fd.append("inference_style", $("inferenceStyle").value);
    fd.append("inference_space_cm", $("inferenceHeight").value || "10");
    fd.append("use_ai", $("useAi").checked ? "true" : "false");
    fd.append("gemini_api_key", $("geminiKey").value.trim());

    if (append && currentProject && currentProject.job_id) {
      fd.append("job_id", currentProject.job_id);
      fd.append("sheet_slot", String(currentProject.reports.length + 1));
    } else {
      fd.append("sheet_slot", "1");
    }

    const stepMsg = $("useAi").checked
      ? "Uploading, parsing notebooks & drafting Introduction/Methodology with Gemini AI..."
      : "Uploading and parsing Lab Sheet & .ipynb files...";
    setBusy(true, stepMsg);

    try {
      const resp = await fetch("/api/parse", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.detail || "Failed to parse uploaded files.");
      }

      if (append && currentProject) {
        currentProject.reports.push(data.report);
        syncSettingsIntoProject();
      } else {
        currentProject = data.project;
        syncSettingsIntoProject();
      }

      renderEditor();
      $("recompileBtn").disabled = false;
      $("compileRawTexBtn").disabled = !allowRawTex;

      if (data.ai_warning) {
        showStatus(data.ai_warning, "warn");
      }

      if (autoCompile) {
        await compileCurrentProject(true);
      } else {
        switchTab("editor");
        showStatus("Files parsed! Review/edit any section below and click Recompile PDF.", "info");
      }
    } catch (err) {
      showStatus(err.message || String(err), "error");
    } finally {
      setBusy(false);
    }
  }

  async function compileCurrentProject(keepBusyManaged = false) {
    if (!currentProject) return;
    syncSettingsIntoProject();
    setBusy(true, "Compiling LaTeX report into PDF with pdflatex...");
    try {
      const resp = await fetch("/api/compile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(currentProject),
      });
      const data = await resp.json();
      applyCompileResponse(data);
    } catch (err) {
      showStatus(err.message || String(err), "error");
    } finally {
      if (!keepBusyManaged) setBusy(false);
    }
  }

  async function compileRawTex() {
    if (!currentProject || !currentProject.job_id || !allowRawTex) return;
    setBusy(true, "Compiling edited LaTeX source...");
    try {
      const resp = await fetch("/api/compile-raw-tex", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: currentProject.job_id,
          tex_source: $("texEditor").value,
          download_filename: lastDownloadFilename,
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.detail || "Raw LaTeX compilation failed.");
      }
      applyCompileResponse(data);
    } catch (err) {
      showStatus(err.message || String(err), "error");
    } finally {
      setBusy(false);
    }
  }

  function applyCompileResponse(data) {
    if (data.tex_source) {
      $("texEditor").value = data.tex_source;
    }

    if (!data.success) {
      showStatus(`${data.error_message || "Compilation failed"}\n\n${data.log_excerpt || ""}`, "error");
      switchTab("latex");
      return;
    }

    lastDownloadFilename = data.download_filename || "lab_report.pdf";
    const startPg = currentProject ? currentProject.settings.starting_page : 1;
    const endPg = startPg + data.page_count - 1;
    $("pageCountInfo").textContent = `${data.page_count} page(s) (Pages ${startPg}–${endPg})`;

    $("dlPdfBtn").href = data.download_pdf_url;
    $("dlPdfBtn").setAttribute("download", lastDownloadFilename);
    $("dlPdfBtn").classList.remove("disabled");

    $("dlTexBtn").href = data.tex_url;
    $("dlTexBtn").classList.remove("disabled");

    $("dlZipBtn").href = data.zip_url;
    $("dlZipBtn").classList.remove("disabled");

    const gallery = $("pageGallery");
    gallery.innerHTML = "";
    (data.preview_urls || []).forEach((url, idx) => {
      const card = document.createElement("div");
      card.className = "page-card";
      const img = document.createElement("img");
      img.src = url;
      img.alt = `Page ${startPg + idx}`;
      const lbl = document.createElement("div");
      lbl.className = "page-card-label";
      lbl.textContent = `Page ${startPg + idx}`;
      card.appendChild(img);
      card.appendChild(lbl);
      gallery.appendChild(card);
    });

    $("pdfIframe").src = `${data.pdf_url}?t=${Date.now()}`;
    $("previewEmpty").classList.add("hidden");
    $("previewContent").classList.remove("hidden");

    switchTab("preview");
    showStatus(`PDF generated successfully (${data.page_count} pages). Ready to download!`, "success");
  }

  function setBusy(busy, message = "") {
    if (busyTimer) {
      clearInterval(busyTimer);
      busyTimer = null;
    }
    $("parseAndGenerateBtn").disabled = busy;
    $("parseOnlyBtn").disabled = busy;
    $("appendSheetBtn").disabled = busy;
    if (currentProject) {
      $("recompileBtn").disabled = busy;
      $("compileRawTexBtn").disabled = busy || !allowRawTex;
    }
    if (busy && message) {
      const started = Date.now();
      showStatus(`${message} (0s)`, "info");
      busyTimer = setInterval(() => {
        const secs = Math.floor((Date.now() - started) / 1000);
        showStatus(`${message} (${secs}s)`, "info");
      }, 1000);
    }
  }

  function renderEditor() {
    const container = $("editorContent");
    if (!currentProject || !currentProject.reports.length) {
      $("editorEmpty").classList.remove("hidden");
      container.classList.add("hidden");
      return;
    }

    $("editorEmpty").classList.add("hidden");
    container.classList.remove("hidden");
    container.innerHTML = "";

    currentProject.reports.forEach((rep, rIdx) => {
      const sheetBox = document.createElement("div");
      sheetBox.className = "sheet-box";

      const head = document.createElement("div");
      head.className = "sheet-header";
      head.innerHTML = `<h3>Lab Sheet #${rIdx + 1}: ${escapeHtml(rep.lab_sheet_label)}</h3>`;
      if (currentProject.reports.length > 1) {
        const rmBtn = document.createElement("button");
        rmBtn.type = "button";
        rmBtn.className = "btn btn-outline btn-sm";
        rmBtn.textContent = "Remove Sheet";
        rmBtn.onclick = () => {
          currentProject.reports.splice(rIdx, 1);
          renderEditor();
        };
        head.appendChild(rmBtn);
      }
      sheetBox.appendChild(head);

      sheetBox.appendChild(
        makeInputRow("Lab Sheet Label", rep.lab_sheet_label, (v) => (rep.lab_sheet_label = v))
      );
      sheetBox.appendChild(
        makeInputRow("Experiment Title", rep.experiment_title, (v) => (rep.experiment_title = v))
      );
      sheetBox.appendChild(
        makeTextareaRow("Aim", rep.aim, 3, (v) => (rep.aim = v))
      );
      sheetBox.appendChild(
        makeTextareaRow("Introduction", rep.introduction, 4, (v) => (rep.introduction = v))
      );

      rep.exercises.forEach((ex, eIdx) => {
        const exCard = document.createElement("div");
        exCard.className = "exercise-card";
        exCard.innerHTML = `<strong>${escapeHtml(ex.title || `Exercise ${eIdx + 1}`)}</strong>`;

        exCard.appendChild(
          makeInputRow("Exercise Heading", ex.title, (v) => (ex.title = v))
        );
        exCard.appendChild(
          makeTextareaRow("Problem Statement", ex.problem_statement, 3, (v) => (ex.problem_statement = v))
        );
        exCard.appendChild(
          makeTextareaRow("Dataset Details (optional)", ex.dataset_details, 2, (v) => (ex.dataset_details = v))
        );
        exCard.appendChild(
          makeTextareaRow("Methodology (optional)", ex.methodology, 2, (v) => (ex.methodology = v))
        );

        ex.cells.forEach((cell) => {
          const cellCard = document.createElement("div");
          cellCard.className = "cell-card";

          const cellHead = document.createElement("div");
          cellHead.className = "cell-card-head";
          const chkLabel = document.createElement("label");
          chkLabel.className = "checkbox-row";
          const chk = document.createElement("input");
          chk.type = "checkbox";
          chk.checked = cell.include;
          chk.onchange = () => (cell.include = chk.checked);
          chkLabel.appendChild(chk);
          chkLabel.appendChild(document.createTextNode(`Include Code Cell ${cell.cell_index}`));
          cellHead.appendChild(chkLabel);
          cellCard.appendChild(cellHead);

          const codeTa = document.createElement("textarea");
          codeTa.className = "code-textarea";
          codeTa.rows = Math.min(10, Math.max(3, (cell.source.match(/\n/g) || []).length + 1));
          codeTa.value = cell.source;
          codeTa.oninput = () => (cell.source = codeTa.value);
          cellCard.appendChild(codeTa);

          cell.outputs.forEach((out, oIdx) => {
            const outWrap = document.createElement("div");
            outWrap.style.marginTop = "8px";
            const oChkLabel = document.createElement("label");
            oChkLabel.className = "checkbox-row";
            const oChk = document.createElement("input");
            oChk.type = "checkbox";
            oChk.checked = out.include;
            oChk.onchange = () => (out.include = oChk.checked);
            oChkLabel.appendChild(oChk);
            oChkLabel.appendChild(
              document.createTextNode(`Include ${out.kind.toUpperCase()} output #${oIdx + 1}`)
            );
            outWrap.appendChild(oChkLabel);

            if (out.kind === "image" && out.image_url) {
              const img = document.createElement("img");
              img.src = out.image_url;
              img.className = "fig-thumb";
              outWrap.appendChild(img);
            } else if (out.kind === "text" || out.kind === "error") {
              const oTa = document.createElement("textarea");
              oTa.className = "code-textarea";
              oTa.rows = 3;
              oTa.value = out.text;
              oTa.oninput = () => (out.text = oTa.value);
              outWrap.appendChild(oTa);
            } else if (out.kind === "table" && out.table) {
              const info = document.createElement("div");
              info.className = "hint";
              info.textContent = `Table: ${out.table.headers.length} columns x ${out.table.rows.length} rows`;
              outWrap.appendChild(info);
            }
            cellCard.appendChild(outWrap);
          });

          exCard.appendChild(cellCard);
        });

        sheetBox.appendChild(exCard);
      });

      const infToggle = document.createElement("label");
      infToggle.className = "checkbox-row";
      infToggle.style.marginTop = "12px";
      const infChk = document.createElement("input");
      infChk.type = "checkbox";
      infChk.checked = rep.include_inference;
      infChk.onchange = () => (rep.include_inference = infChk.checked);
      infToggle.appendChild(infChk);
      infToggle.appendChild(
        document.createTextNode("Include blank handwritten Inference space at end of this Lab Sheet")
      );
      sheetBox.appendChild(infToggle);

      container.appendChild(sheetBox);
    });
  }

  function makeInputRow(labelText, value, onChange) {
    const div = document.createElement("div");
    div.className = "field";
    div.style.marginTop = "8px";
    const lbl = document.createElement("label");
    lbl.textContent = labelText;
    const inp = document.createElement("input");
    inp.type = "text";
    inp.value = value || "";
    inp.oninput = () => onChange(inp.value);
    div.appendChild(lbl);
    div.appendChild(inp);
    return div;
  }

  function makeTextareaRow(labelText, value, rows, onChange) {
    const div = document.createElement("div");
    div.className = "field";
    div.style.marginTop = "8px";
    const lbl = document.createElement("label");
    lbl.textContent = labelText;
    const ta = document.createElement("textarea");
    ta.rows = rows;
    ta.value = value || "";
    ta.oninput = () => onChange(ta.value);
    div.appendChild(lbl);
    div.appendChild(ta);
    return div;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  $("parseAndGenerateBtn").addEventListener("click", () => parseInputs({ append: false, autoCompile: true }));
  $("parseOnlyBtn").addEventListener("click", () => parseInputs({ append: false, autoCompile: false }));
  $("appendSheetBtn").addEventListener("click", () => parseInputs({ append: true, autoCompile: true }));
  $("recompileBtn").addEventListener("click", () => compileCurrentProject(false));
  $("compileRawTexBtn").addEventListener("click", compileRawTex);
})();
