"""Zero-dependency local web Studio for LipiTeX (editor, PDF preview, doctor, translit, auto-update)."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from lipitex import __version__
from lipitex.builder import build_tex, locate_tex_tree
from lipitex.fonts import check_script_fonts, check_tex_packages, detect_engines
from lipitex.hmst_lint import autofix_text, lint_text
from lipitex.scripts import SCRIPT_BY_KEY, analyze_text
from lipitex.translit import hk_to_iast, wylie_to_tibetan


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_DIR = PROJECT_ROOT / "data" / "workspace"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
ASSETS_DIR = PROJECT_ROOT / "assets"
DEFAULT_PORT = 3198


def get_git_info() -> Dict[str, Any]:
    """Return local git branch, short commit SHA, and dirty status."""
    git = shutil.which("git")
    if not git or not (PROJECT_ROOT / ".git").exists():
        return {"available": False, "branch": None, "commit": None, "dirty": False}

    def _run(*args: str) -> str:
        proc = subprocess.run(
            [git, *args],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    branch = _run("rev-parse", "--abbrev-ref", "HEAD")
    commit = _run("rev-parse", "--short", "HEAD")
    status = _run("status", "--porcelain")
    return {
        "available": True,
        "branch": branch or "main",
        "commit": commit or "unknown",
        "dirty": bool(status),
    }


def compute_code_mtime_ms() -> int:
    """Compute the latest modification timestamp across LipiTeX source and TeX files."""
    latest = 0.0
    for rel in ("src/lipitex", "tex/latex/lipitex", "templates"):
        root = PROJECT_ROOT / rel
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                try:
                    mtime = path.stat().st_mtime
                    if mtime > latest:
                        latest = mtime
                except OSError:
                    pass
    return int(latest * 1000)


def perform_git_update() -> Dict[str, Any]:
    """Pull fast-forward updates from origin/main when working tree is clean."""
    git = shutil.which("git")
    if not git or not (PROJECT_ROOT / ".git").exists():
        return {"ok": False, "updated": False, "message": "Not a Git checkout."}

    info = get_git_info()
    if info["dirty"]:
        return {
            "ok": False,
            "updated": False,
            "commit": info["commit"],
            "message": "Local uncommitted changes detected; skipping automatic pull.",
        }

    before = info["commit"]
    proc = subprocess.run(
        [git, "pull", "--ff-only", "origin", "main"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    after_info = get_git_info()
    after = after_info["commit"]
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        return {
            "ok": False,
            "updated": False,
            "commit": after,
            "message": f"git pull failed: {err}",
        }

    updated = before != after
    return {
        "ok": True,
        "updated": updated,
        "before": before,
        "commit": after,
        "message": f"Updated {before} -> {after}." if updated else f"Already up to date ({after}).",
    }


def _ensure_workspace() -> Path:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    main_tex = WORKSPACE_DIR / "main.tex"
    if not main_tex.is_file():
        src = TEMPLATES_DIR / "philology-article" / "main.tex"
        if src.is_file():
            shutil.copy2(src, main_tex)
        else:
            main_tex.write_text(
                "\\documentclass{lipitex-article}\n\\begin{document}\nHello LipiTeX.\n\\end{document}\n",
                encoding="utf-8",
            )
    return main_tex


STUDIO_HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>LipiTeX Studio</title>
  <link rel="icon" type="image/png" href="/assets/lipitex-icon.png" />
  <style>
    :root {
      --bg: #0b1220;
      --panel: #111a2e;
      --panel-2: #17233d;
      --border: #243456;
      --text: #e6eefc;
      --muted: #93a7cc;
      --accent: #38bdf8;
      --accent-2: #2563eb;
      --ok: #34d399;
      --warn: #fbbf24;
      --err: #f87171;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
      height: 100vh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 16px;
      background: linear-gradient(90deg, #0d1629, #13203b);
      border-bottom: 1px solid var(--border);
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 16px;
      letter-spacing: 0.2px;
    }
    .brand img {
      width: 30px;
      height: 30px;
      border-radius: 7px;
    }
    .badge {
      font-size: 11px;
      font-weight: 600;
      color: var(--accent);
      background: rgba(56, 189, 248, 0.12);
      border: 1px solid rgba(56, 189, 248, 0.35);
      padding: 2px 8px;
      border-radius: 999px;
    }
    .controls {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }
    select, button, input {
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 7px;
      padding: 6px 10px;
      font-size: 13px;
    }
    button {
      cursor: pointer;
      transition: background 0.15s, border-color 0.15s;
    }
    button:hover {
      border-color: var(--accent);
    }
    button.primary {
      background: linear-gradient(135deg, var(--accent-2), #0284c7);
      border-color: transparent;
      font-weight: 600;
    }
    button.primary:hover {
      filter: brightness(1.08);
    }
    .subbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 7px 14px;
      background: var(--panel);
      border-bottom: 1px solid var(--border);
      flex-wrap: wrap;
    }
    .macro-bar, .translit-bar {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .macro-btn {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      padding: 3px 8px;
      background: #0f192d;
    }
    .translit-bar input {
      width: 190px;
      padding: 4px 8px;
      font-size: 12px;
    }
    .translit-out {
      font-size: 13px;
      color: var(--accent);
      min-width: 90px;
      padding: 0 4px;
    }
    main {
      flex: 1;
      display: grid;
      grid-template-columns: 1fr 1fr;
      min-height: 0;
    }
    .pane {
      display: flex;
      flex-direction: column;
      min-height: 0;
      border-right: 1px solid var(--border);
    }
    .pane:last-child { border-right: none; }
    .pane-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 6px 12px;
      background: #0e1729;
      border-bottom: 1px solid var(--border);
      font-size: 12px;
      color: var(--muted);
    }
    textarea#editor {
      flex: 1;
      width: 100%;
      resize: none;
      border: none;
      outline: none;
      padding: 14px;
      background: #0a101d;
      color: #edf3ff;
      font-family: "SF Mono", Menlo, Monaco, "Gentium Plus", "Noto Serif Tangut", monospace;
      font-size: 13.5px;
      line-height: 1.55;
      tab-size: 2;
    }
    iframe#pdfFrame {
      flex: 1;
      width: 100%;
      border: none;
      background: #1a2234;
    }
    .lint-panel {
      flex: 1;
      overflow-y: auto;
      padding: 12px 14px;
      background: #0a101d;
      display: none;
      flex-direction: column;
      gap: 8px;
    }
    .lint-panel.active { display: flex; }
    .lint-summary {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 10px;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 12.5px;
    }
    .lint-item {
      padding: 8px 10px;
      background: var(--panel);
      border: 1px solid var(--border);
      border-left: 3px solid var(--warn);
      border-radius: 7px;
      cursor: pointer;
      font-size: 12.5px;
    }
    .lint-item.sev-error { border-left-color: var(--err); }
    .lint-item.sev-info { border-left-color: var(--accent); }
    .lint-item:hover { border-color: var(--accent); }
    .lint-meta { display: flex; justify-content: space-between; color: var(--muted); font-size: 11px; margin-bottom: 3px; }
    .lint-excerpt { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: var(--accent); font-size: 11.5px; margin-top: 3px; }
    .tab-btn { padding: 2px 8px; font-size: 11px; }
    .tab-btn.active { border-color: var(--accent); color: var(--accent); }
    .status-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 7px 14px;
      background: #0d1526;
      border-top: 1px solid var(--border);
      font-size: 12px;
      color: var(--muted);
    }
    .status-ok { color: var(--ok); }
    .status-warn { color: var(--warn); }
    .status-err { color: var(--err); }
    dialog {
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      max-width: 680px;
      width: 92vw;
    }
    dialog::backdrop { background: rgba(3, 7, 18, 0.72); }
    pre.diag {
      background: #09101d;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
      font-size: 12px;
      overflow: auto;
      max-height: 55vh;
      white-space: pre-wrap;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <img src="/assets/lipitex-icon.png" alt="LipiTeX" />
      <span>LipiTeX Studio</span>
      <span id="versionBadge" class="badge">v0.1.0</span>
    </div>
    <div class="controls">
      <select id="templateSelect" title="載入模板">
        <option value="">Load template…</option>
        <option value="hmst-paper">HMST Philological Paper (Tibetology)</option>
        <option value="philology-article">Philology Article (8 Scripts)</option>
        <option value="sanskrit-edition">Sanskrit Critical Edition (Multi-Footnotes)</option>
        <option value="minimal-multilingual">Minimal Multilingual</option>
      </select>
      <select id="hmstProfile" title="HMST 審查模式">
        <option value="hmst-en" selected>HMST-EN</option>
        <option value="hmst-zh">HMST-ZH</option>
      </select>
      <button id="lintBtn" title="執行 HMST 語文學格式審查">HMST Audit</button>
      <select id="engineSelect" title="TeX 引擎">
        <option value="lualatex" selected>LuaLaTeX (Recommended)</option>
        <option value="xelatex">XeLaTeX</option>
      </select>
      <button id="buildBtn" class="primary">Compile (⌘S)</button>
      <button id="doctorBtn">Doctor</button>
      <button id="updateBtn">Update</button>
    </div>
  </header>

  <div class="subbar">
    <div class="macro-bar">
      <button class="macro-btn" data-snippet="\\skt{}">\\skt</button>
      <button class="macro-btn" data-snippet="\\iast{}">\\iast</button>
      <button class="macro-btn" data-snippet="\\tib{}">\\tib</button>
      <button class="macro-btn" data-snippet="\\tangut{}">\\tangut</button>
      <button class="macro-btn" data-snippet="\\zh{}">\\zh</button>
      <button class="macro-btn" data-snippet="\\phon{}">\\phon</button>
      <button class="macro-btn" data-snippet="\\de{}">\\de</button>
      <button class="macro-btn" data-snippet="\\ru{}">\\ru</button>
      <button class="macro-btn" data-snippet="\\recon{}">\\recon</button>
      <button class="macro-btn" data-snippet="\\folio{}">\\folio</button>
      <button class="macro-btn" data-snippet="\\parspan{}{}">\\parspan</button>
      <button class="macro-btn" data-snippet="\\critnote{}{}">\\critnote</button>
      <button class="macro-btn" data-snippet="\\appnote{}">\\appnote</button>
      <button class="macro-btn" data-snippet="\\hmstequiv{}{}{}">\\hmstequiv</button>
      <button class="macro-btn" data-snippet="\\hmstcite{}{}">\\hmstcite</button>
      <button class="macro-btn" data-snippet="\\foliomark{}">\\foliomark</button>
    </div>
    <div class="translit-bar">
      <select id="translitScheme">
        <option value="hk">HK → IAST</option>
        <option value="wylie">Wylie → བོད་ཡིག</option>
      </select>
      <input id="translitInput" type="text" placeholder="prajJApAramitA / bod skad du /" />
      <span id="translitOut" class="translit-out"></span>
      <button id="insertTranslitBtn">Insert</button>
    </div>
  </div>

  <main>
    <section class="pane">
      <div class="pane-head">
        <span>main.tex (UTF-8)</span>
        <span id="scriptStats">Analyzing scripts…</span>
      </div>
      <textarea id="editor" spellcheck="false"></textarea>
    </section>
    <section class="pane">
      <div class="pane-head">
        <div style="display:flex;gap:6px;align-items:center;">
          <button id="tabPdfBtn" class="tab-btn active">PDF Preview</button>
          <button id="tabLintBtn" class="tab-btn">HMST Audit <span id="lintCountBadge"></span></button>
        </div>
        <div>
          <a id="downloadPdf" href="/api/pdf" download="lipitex-output.pdf" style="color:var(--accent);text-decoration:none;margin-right:10px;">Download PDF</a>
          <button id="logBtn" style="padding:2px 8px;font-size:11px;">Log</button>
        </div>
      </div>
      <iframe id="pdfFrame" title="PDF Preview"></iframe>
      <div id="lintPanel" class="lint-panel">
        <div class="lint-summary">
          <span id="lintSummaryText">Click “HMST Audit” to check philological conventions (HMST §1–§20).</span>
          <button id="lintFixBtn" style="padding:3px 9px;font-size:11.5px;">Auto-Fix Safe Issues</button>
        </div>
        <div id="lintList" style="display:flex;flex-direction:column;gap:7px;"></div>
      </div>
    </section>
  </main>

  <div class="status-bar">
    <span id="statusText">Ready.</span>
    <span id="gitInfo"></span>
  </div>

  <dialog id="modal">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
      <strong id="modalTitle">Diagnostics</strong>
      <button id="closeModalBtn">Close</button>
    </div>
    <pre id="modalBody" class="diag"></pre>
  </dialog>

  <script>
    const editor = document.getElementById("editor");
    const pdfFrame = document.getElementById("pdfFrame");
    const statusText = document.getElementById("statusText");
    const scriptStats = document.getElementById("scriptStats");
    const engineSelect = document.getElementById("engineSelect");
    const templateSelect = document.getElementById("templateSelect");
    const versionBadge = document.getElementById("versionBadge");
    const gitInfo = document.getElementById("gitInfo");
    const modal = document.getElementById("modal");
    const modalTitle = document.getElementById("modalTitle");
    const modalBody = document.getElementById("modalBody");
    const translitScheme = document.getElementById("translitScheme");
    const translitInput = document.getElementById("translitInput");
    const translitOut = document.getElementById("translitOut");
    const hmstProfile = document.getElementById("hmstProfile");
    const lintPanel = document.getElementById("lintPanel");
    const lintList = document.getElementById("lintList");
    const lintSummaryText = document.getElementById("lintSummaryText");
    const lintCountBadge = document.getElementById("lintCountBadge");
    const tabPdfBtn = document.getElementById("tabPdfBtn");
    const tabLintBtn = document.getElementById("tabLintBtn");
    let lastLog = "No build log yet.";

    function switchRightTab(mode) {
      const showLint = mode === "lint";
      pdfFrame.style.display = showLint ? "none" : "block";
      lintPanel.classList.toggle("active", showLint);
      tabPdfBtn.classList.toggle("active", !showLint);
      tabLintBtn.classList.toggle("active", showLint);
    }
    tabPdfBtn.onclick = () => switchRightTab("pdf");
    tabLintBtn.onclick = () => switchRightTab("lint");

    function jumpToLine(lineNo) {
      const lines = editor.value.split("\\n");
      let pos = 0;
      for (let i = 0; i < Math.min(lineNo - 1, lines.length); i++) {
        pos += lines[i].length + 1;
      }
      editor.focus();
      editor.setSelectionRange(pos, pos + (lines[lineNo - 1] || "").length);
    }

    function renderLintReport(data) {
      const s = data.summary || {total: 0, errors: 0, warnings: 0, info: 0};
      lintCountBadge.textContent = s.total ? `(${s.total})` : "(✓)";
      lintSummaryText.textContent = s.total
        ? `HMST (${data.profile}): ${s.errors} error(s), ${s.warnings} warning(s), ${s.info} info`
        : `HMST (${data.profile}): 0 issues — fully compliant!`;
      lintList.innerHTML = "";
      (data.issues || []).forEach((it) => {
        const div = document.createElement("div");
        div.className = `lint-item sev-${it.severity}`;
        const meta = document.createElement("div");
        meta.className = "lint-meta";
        meta.textContent = `L${it.line}:${it.column} · ${it.rule_id} (${it.section}) · ${it.context}${it.fixable ? " · [auto-fixable]" : ""}`;
        const msg = document.createElement("div");
        msg.textContent = it.message + (it.suggestion ? ` → ${it.suggestion}` : "");
        const ex = document.createElement("div");
        ex.className = "lint-excerpt";
        ex.textContent = it.excerpt;
        div.appendChild(meta);
        div.appendChild(msg);
        div.appendChild(ex);
        div.onclick = () => jumpToLine(it.line);
        lintList.appendChild(div);
      });
    }

    async function runHmstLint() {
      setStatus(`Running HMST Audit (${hmstProfile.value})…`);
      const res = await fetch("/api/lint", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({content: editor.value, profile: hmstProfile.value}),
      });
      const data = await res.json();
      renderLintReport(data);
      switchRightTab("lint");
      const s = data.summary || {total: 0, errors: 0};
      setStatus(
        s.total ? `HMST Audit: ${s.errors} error(s), ${s.warnings} warning(s).` : "HMST Audit passed (0 issues).",
        s.errors ? "status-err" : (s.total ? "status-warn" : "status-ok")
      );
    }

    document.getElementById("lintBtn").onclick = runHmstLint;
    document.getElementById("lintFixBtn").onclick = async () => {
      const res = await fetch("/api/lint/fix", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({content: editor.value, profile: hmstProfile.value}),
      });
      const data = await res.json();
      if (data.fixes > 0) {
        editor.value = data.content;
        refreshScriptStats();
      }
      renderLintReport(data.report);
      setStatus(`Applied ${data.fixes} safe HMST autofix(es).`, "status-ok");
    };

    function showModal(title, body) {
      modalTitle.textContent = title;
      modalBody.textContent = body;
      modal.showModal();
    }
    document.getElementById("closeModalBtn").onclick = () => modal.close();

    function setStatus(msg, cls = "") {
      statusText.className = cls;
      statusText.textContent = msg;
    }

    function insertAtCursor(snippet) {
      const start = editor.selectionStart;
      const end = editor.selectionEnd;
      const selected = editor.value.slice(start, end);
      let text = snippet;
      if (snippet.endsWith("{}") && selected) {
        text = snippet.slice(0, -1) + selected + "}";
      }
      editor.setRangeText(text, start, end, "end");
      if (snippet.endsWith("{}") && !selected) {
        editor.selectionStart = editor.selectionEnd = start + snippet.length - 1;
      }
      editor.focus();
      refreshScriptStats();
    }

    document.querySelectorAll(".macro-btn").forEach((btn) => {
      btn.onclick = () => insertAtCursor(btn.dataset.snippet);
    });

    async function refreshScriptStats() {
      try {
        const res = await fetch("/api/check", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({content: editor.value}),
        });
        const data = await res.json();
        const parts = Object.entries(data.counts || {}).map(([k, v]) => `${k}:${v}`);
        scriptStats.textContent = parts.length ? parts.join(" · ") : "ASCII only";
      } catch (_) {}
    }

    async function loadInitial() {
      const [hRes, docRes] = await Promise.all([fetch("/api/health"), fetch("/api/document")]);
      const health = await hRes.json();
      const doc = await docRes.json();
      versionBadge.textContent = `v${health.version} (${health.commit || "local"})`;
      gitInfo.textContent = `Branch: ${health.branch || "local"} · Port ${health.port}`;
      editor.value = doc.content || "";
      refreshScriptStats();
      if (doc.hasPdf) {
        pdfFrame.src = `/api/pdf?t=${Date.now()}`;
      } else {
        compileDoc();
      }
    }

    async function compileDoc() {
      setStatus(`Compiling with ${engineSelect.value}…`);
      try {
        const res = await fetch("/api/build", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({content: editor.value, engine: engineSelect.value}),
        });
        const data = await res.json();
        lastLog = data.log || "No log output.";
        if (data.ok) {
          pdfFrame.src = `/api/pdf?t=${Date.now()}`;
          if (data.missingCharacters && data.missingCharacters.length) {
            setStatus(`Compiled (${engineSelect.value}) — ${data.missingCharacters.length} missing glyph warning(s).`, "status-warn");
          } else {
            setStatus(`Compiled cleanly (${engineSelect.value}) — 0 missing glyphs.`, "status-ok");
          }
        } else {
          setStatus(`Build failed (${engineSelect.value}). Click Log for details.`, "status-err");
          showModal("Build Error Log", lastLog);
        }
      } catch (err) {
        setStatus(`Request failed: ${err}`, "status-err");
      }
    }

    document.getElementById("buildBtn").onclick = compileDoc;
    document.getElementById("logBtn").onclick = () => showModal("Build Log", lastLog);

    templateSelect.onchange = async () => {
      const tpl = templateSelect.value;
      if (!tpl) return;
      const res = await fetch(`/api/template?name=${encodeURIComponent(tpl)}`);
      const data = await res.json();
      if (data.content) {
        editor.value = data.content;
        refreshScriptStats();
        compileDoc();
      }
      templateSelect.value = "";
    };

    document.getElementById("doctorBtn").onclick = async () => {
      setStatus("Running LipiTeX Doctor…");
      const res = await fetch("/api/doctor");
      const data = await res.json();
      showModal("LipiTeX Environment & Font Doctor", data.report);
      setStatus("Doctor check complete.", "status-ok");
    };

    document.getElementById("updateBtn").onclick = async () => {
      setStatus("Checking GitHub for updates…");
      const res = await fetch("/api/update", {method: "POST"});
      const data = await res.json();
      if (data.ok) {
        setStatus(data.message, "status-ok");
        if (data.updated) {
          showModal("LipiTeX Updated", `${data.message}\\n\\nClick the LipiTeX Dock icon (or refresh in 2s) to load the latest version.`);
          setTimeout(() => location.reload(), 2000);
        }
      } else {
        setStatus(data.message || "Update skipped.", "status-warn");
      }
    };

    async function runTranslit() {
      const text = translitInput.value.trim();
      if (!text) { translitOut.textContent = ""; return; }
      const res = await fetch("/api/translit", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({scheme: translitScheme.value, text}),
      });
      const data = await res.json();
      translitOut.textContent = data.result || "";
    }
    translitInput.oninput = runTranslit;
    translitScheme.onchange = runTranslit;
    document.getElementById("insertTranslitBtn").onclick = () => {
      if (!translitOut.textContent) return;
      const wrapped = translitScheme.value === "wylie"
        ? `\\tib{${translitOut.textContent}}`
        : `\\iast{${translitOut.textContent}}`;
      insertAtCursor(wrapped);
    };

    window.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        compileDoc();
      }
    });

    editor.addEventListener("input", () => {
      clearTimeout(window.__statTimer);
      window.__statTimer = setTimeout(refreshScriptStats, 400);
    });

    loadInitial();
  </script>
</body>
</html>
"""


def _format_doctor_report() -> str:
    lines = [f"LipiTeX v{__version__} — Environment & Font Doctor\n", "1. TeX Engines & Tooling"]
    for eng in detect_engines():
        mark = "OK" if eng.path else "MISSING"
        lines.append(f"   [{mark:<7}] {eng.name:<16} {eng.path or 'not found'}")
    tex_tree = locate_tex_tree()
    lines.append(f"\n2. LipiTeX Package Tree\n   {'OK: ' + str(tex_tree) if tex_tree else 'NOT FOUND'}")
    lines.append("\n3. Key TeX Live Packages")
    for pkg, ok in check_tex_packages():
        lines.append(f"   [{'OK' if ok else 'MISSING':<7}] {pkg}")
    lines.append("\n4. Multilingual Script Fonts")
    for res in check_script_fonts():
        if res.resolved_font:
            lines.append(f"   [OK     ] {res.script.label:<28} -> {res.resolved_font}")
        else:
            recs = ", ".join(res.script.recommended_fonts[:3])
            lines.append(f"   [MISSING] {res.script.label:<28} (install e.g. {recs})")
    return "\n".join(lines)


def create_handler(port: int, started_at_ms: int, git_commit: Optional[str]):
    class LipiTeXStudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8") or "{}")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                raw = STUDIO_HTML.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/assets/lipitex-icon.png":
                icon_path = ASSETS_DIR / "lipitex-icon.png"
                if icon_path.is_file():
                    raw = icon_path.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return

            if path == "/api/health":
                git_info = get_git_info()
                self._send_json(
                    {
                        "app": "lipitex",
                        "version": __version__,
                        "port": port,
                        "startedAtMs": started_at_ms,
                        "startedCommit": git_commit,
                        "commit": git_info.get("commit"),
                        "branch": git_info.get("branch"),
                    }
                )
                return

            if path == "/api/document":
                main_tex = _ensure_workspace()
                pdf_path = WORKSPACE_DIR / "main.pdf"
                self._send_json(
                    {
                        "content": main_tex.read_text(encoding="utf-8"),
                        "hasPdf": pdf_path.is_file(),
                    }
                )
                return

            if path == "/api/template":
                from urllib.parse import parse_qs

                qs = parse_qs(parsed.query)
                name = (qs.get("name") or [""])[0]
                if name not in ("hmst-paper", "philology-article", "sanskrit-edition", "minimal-multilingual"):
                    self._send_json({"error": "Unknown template"}, HTTPStatus.BAD_REQUEST)
                    return
                tpl = TEMPLATES_DIR / name / "main.tex"
                if not tpl.is_file():
                    self._send_json({"error": "Template missing"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"content": tpl.read_text(encoding="utf-8")})
                return

            if path == "/api/pdf":
                pdf_path = WORKSPACE_DIR / "main.pdf"
                if not pdf_path.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND, "No PDF built yet.")
                    return
                raw = pdf_path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
                return

            if path == "/api/doctor":
                self._send_json({"report": _format_doctor_report()})
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/shutdown":
                self._send_json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            if path == "/api/check":
                body = self._read_json()
                analysis = analyze_text(str(body.get("content", "")))
                counts = {SCRIPT_BY_KEY[k].label: v for k, v in analysis.counts.items()}
                self._send_json({"counts": counts, "nfdLines": analysis.nfd_lines})
                return

            if path == "/api/lint":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                report = lint_text(content, filename="main.tex", profile=profile)
                self._send_json(report.to_dict())
                return

            if path == "/api/lint/fix":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                fixed, fixes = autofix_text(content, profile=profile)
                report = lint_text(fixed, filename="main.tex", profile=profile)
                self._send_json({"content": fixed, "fixes": fixes, "report": report.to_dict()})
                return

            if path == "/api/translit":
                body = self._read_json()
                scheme = str(body.get("scheme", "hk"))
                text = str(body.get("text", ""))
                result = wylie_to_tibetan(text) if scheme == "wylie" else hk_to_iast(text)
                self._send_json({"result": result})
                return

            if path == "/api/build":
                body = self._read_json()
                content = str(body.get("content", ""))
                engine = str(body.get("engine", "lualatex"))
                main_tex = _ensure_workspace()
                main_tex.write_text(content, encoding="utf-8")
                try:
                    res = build_tex(main_tex, engine=engine, output_dir=WORKSPACE_DIR, use_latexmk=True)
                    log_tail = ""
                    if res.log_path and res.log_path.is_file():
                        log_text = res.log_path.read_text(encoding="utf-8", errors="replace")
                        log_tail = "\n".join(log_text.splitlines()[-120:])
                    self._send_json(
                        {
                            "ok": res.returncode == 0 and res.pdf_path is not None,
                            "returncode": res.returncode,
                            "missingCharacters": res.missing_characters,
                            "log": log_tail,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "log": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/update":
                result = perform_git_update()
                self._send_json(result)
                if result.get("ok") and result.get("updated"):
                    def _restart() -> None:
                        time.sleep(0.5)
                        self.server.shutdown()
                        os.execv(sys.executable, [sys.executable, "-m", "lipitex.studio", "--port", str(port)])
                    threading.Thread(target=_restart, daemon=True).start()
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    return LipiTeXStudioHandler


def run_studio(port: int = DEFAULT_PORT, host: str = "127.0.0.1") -> None:
    """Start the LipiTeX local Studio HTTP server."""
    _ensure_workspace()
    started_at_ms = int(time.time() * 1000)
    git_commit = get_git_info().get("commit")
    server = ThreadingHTTPServer((host, port), create_handler(port, started_at_ms, git_commit))
    print(f"LipiTeX Studio v{__version__} listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run LipiTeX local Studio server.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    ns = parser.parse_args()
    run_studio(port=ns.port, host=ns.host)
