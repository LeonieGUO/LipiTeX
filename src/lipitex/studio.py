"""Zero-dependency local web Studio for LipiTeX (HMST Proofreader, Lexicon Editor, PDF preview, auto-update)."""

from __future__ import annotations

import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from lipitex import __version__
from lipitex.builder import (
    CHAPTER_PREVIEW_STEM,
    build_tex,
    find_synctex_file,
    get_cached_font_slots,
    locate_tex_tree,
    prepare_chapter_preview_tex,
    synctex_forward,
    synctex_inverse,
)
from lipitex.fonts import check_script_fonts, check_tex_packages, detect_engines
from lipitex.hmst_lint import (
    autofix_text,
    extract_docx_text,
    format_report_markdown,
    lint_text,
    load_hmst_lexicon,
    reset_user_lexicon,
    save_user_lexicon,
)
from lipitex.scripts import SCRIPT_BY_KEY, analyze_text
from lipitex.translit import hk_to_iast, wylie_to_tibetan


PROJECT_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_DIR = PROJECT_ROOT / "data" / "workspace"
SCRATCH_DIR = PROJECT_ROOT / "data" / "scratch"
LOCAL_PAPERS_DIR = PROJECT_ROOT / "data" / "papers"
LOCAL_NOTES_DIR = PROJECT_ROOT / "data" / "notes"
STUDIO_CONFIG_PATH = PROJECT_ROOT / "data" / "studio_config.json"
TEMPLATES_DIR = PROJECT_ROOT / "templates"
ASSETS_DIR = PROJECT_ROOT / "assets"
STUDIO_UI_PATH = Path(__file__).resolve().with_name("studio_ui.html")
VENDOR_PDFJS_DIR = Path(__file__).resolve().parent / "vendor" / "pdfjs"
VENDOR_CM6_DIR = Path(__file__).resolve().parent / "vendor" / "cm6"
DEFAULT_PORT = 3198


def load_studio_config() -> Dict[str, Any]:
    """Read optional local-only Studio workspace config (gitignored under data/)."""
    if STUDIO_CONFIG_PATH.is_file():
        try:
            data = json.loads(STUDIO_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_studio_config(cfg: Dict[str, Any]) -> Path:
    """Persist local-only Studio workspace config under gitignored data/."""
    STUDIO_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    STUDIO_CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return STUDIO_CONFIG_PATH


def set_active_workspace(folder_path: str) -> Path:
    """Switch active workspace to folder_path and record it in recentWorkspaces."""
    p = Path(folder_path).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"Directory does not exist: {folder_path}")
    cfg = load_studio_config()
    recent = [str(Path(x).expanduser().resolve()) for x in cfg.get("recentWorkspaces", []) if isinstance(x, str)]
    p_str = str(p)
    recent = [p_str] + [x for x in recent if x != p_str]
    cfg["workspace"] = p_str
    cfg["recentWorkspaces"] = recent[:12]
    cfg.pop("defaultFile", None)
    cfg.pop("defaultProfile", None)
    save_studio_config(cfg)
    return p


def _slugify_paper_folder(title: str) -> str:
    """Create a filesystem-safe folder name for a newly created paper workspace."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", (title or "").strip())
    cleaned = re.sub(r"\s+", "-", cleaned).strip(" .-_")
    if len(cleaned) > 48:
        cleaned = cleaned[:48].rstrip(" .-_")
    if not cleaned:
        cleaned = f"paper-{time.strftime('%Y%m%d-%H%M%S')}"
    return cleaned


def create_new_paper_workspace(
    title: str,
    content: str,
    *,
    style: str = "hmst-zh",
    folder_name: str = "",
    base_dir: Optional[Path] = None,
) -> Path:
    """Create an isolated folder with main.tex for a new paper and switch active workspace to it."""
    if base_dir is not None:
        parent = Path(base_dir).expanduser().resolve()
    else:
        user_papers = Path.home() / "Documents" / "LipiTeX-Papers" / "papers"
        parent = user_papers if user_papers.is_dir() else LOCAL_PAPERS_DIR
    parent.mkdir(parents=True, exist_ok=True)

    base_slug = _slugify_paper_folder(folder_name.strip() or title)
    target = parent / base_slug
    suffix = 2
    while target.exists():
        target = parent / f"{base_slug}-{suffix}"
        suffix += 1

    target.mkdir(parents=True, exist_ok=False)
    (target / "main.tex").write_text(content, encoding="utf-8")
    set_active_workspace(str(target))
    cfg = load_studio_config()
    if style in ("hmst-en", "hmst-zh"):
        cfg["defaultProfile"] = style
        save_studio_config(cfg)
    return target


def _extract_workspace_title(ws_dir: Path) -> str:
    """Best-effort human-readable title for a LaTeX paper workspace folder."""
    candidates = [
        ws_dir / "sections" / "00_intro.tex",
        ws_dir / "frontmatter" / "cover.tex",
        ws_dir / "main.tex",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            head = path.read_text(encoding="utf-8", errors="replace")[:2500]
        except OSError:
            continue
        for pat in (
            r"\\newcommand\{\\uhhThesisTitle\}\{([^{}]+)\}",
            r"\\title\{([^{}]+)\}",
            r"\\hmstshorttitle\{([^{}]+)\}",
            r"\\Large\\bfseries(?:\\cjkheiti)?\s*\\textbf\{([^{}]+)\}",
            r"\\textbf\{([^}]{6,80})\}",
        ):
            m = re.search(pat, head)
            if m:
                cleaned = re.sub(r"\\[a-zA-Z]+\{([^{}]*)\}", r"\1", m.group(1))
                cleaned = re.sub(r"\\\\|\s+", " ", cleaned).strip(" —-:")
                if cleaned and not cleaned.startswith("\\"):
                    return cleaned[:72]
    return ws_dir.name


def get_workspace_git_status(ws_dir: Path) -> Dict[str, Any]:
    """Inspect whether ws_dir belongs to a user paper Git repository (excluding the LipiTeX tool repo)."""
    git = shutil.which("git")
    if not git or not ws_dir.is_dir():
        return {"available": False, "hasRemote": False}
    proc = subprocess.run(
        [git, "rev-parse", "--show-toplevel"],
        cwd=str(ws_dir),
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"available": False, "hasRemote": False}
    repo_root = Path(proc.stdout.strip()).resolve()
    # Never auto-sync the LipiTeX tool repository itself
    if repo_root == PROJECT_ROOT.resolve():
        return {"available": False, "hasRemote": False}

    def _run(*args: str) -> str:
        r = subprocess.run([git, *args], cwd=str(repo_root), capture_output=True, text=True, timeout=6, check=False)
        return r.stdout.strip() if r.returncode == 0 else ""

    branch = _run("rev-parse", "--abbrev-ref", "HEAD") or "main"
    remote = _run("remote", "get-url", "origin")
    status_lines = [ln for ln in _run("status", "--porcelain").splitlines() if ln.strip()]
    return {
        "available": True,
        "repoRoot": str(repo_root),
        "branch": branch,
        "hasRemote": bool(remote),
        "dirtyCount": len(status_lines),
    }


def sync_workspace_git(ws_dir: Path, *, mode: str = "both", filename: str = "") -> Dict[str, Any]:
    """Safely pull/commit/push edits in a user's Git-backed paper workspace."""
    git = shutil.which("git")
    info = get_workspace_git_status(ws_dir)
    if not git or not info.get("available"):
        return {"ok": False, "synced": False, "message": "目前資料夾未連結 GitHub 雲端倉庫。"}
    repo_root = Path(info["repoRoot"])
    branch = info["branch"]
    has_remote = bool(info["hasRemote"])

    def _run(*args: str, timeout: int = 25) -> subprocess.CompletedProcess:
        return subprocess.run(
            [git, *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    pulled = False
    pushed = False
    committed = False

    # 1. Pull latest changes safely when requested
    if mode in ("pull", "both") and has_remote:
        p = _run("pull", "--rebase", "--autostash", "origin", branch)
        if p.returncode != 0:
            err = (p.stderr or p.stdout).strip()
            return {"ok": False, "synced": False, "message": f"拉取雲端最新版失敗：{err[:180]}"}
        pulled = True

    if mode == "pull":
        sha = _run("rev-parse", "--short", "HEAD").stdout.strip()
        return {
            "ok": True,
            "synced": True,
            "pulled": pulled,
            "pushed": False,
            "commit": sha,
            "message": f"已與雲端同步最新進度（{sha}）。" if has_remote else "本機倉庫已是最新。",
        }

    # 2. Stage changes scoped to the active workspace folder (respecting .gitignore)
    try:
        rel_ws = ws_dir.resolve().relative_to(repo_root).as_posix()
        stage_target = rel_ws if rel_ws and rel_ws != "." else "."
    except ValueError:
        stage_target = "."

    add_p = _run("add", "--", stage_target)
    if add_p.returncode != 0:
        err = (add_p.stderr or add_p.stdout).strip()
        return {"ok": False, "synced": False, "message": f"暫存檔案失敗：{err[:180]}"}

    # Only commit if there are staged changes
    diff_cached = _run("diff", "--cached", "--quiet")
    if diff_cached.returncode != 0:
        ts = time.strftime("%Y-%m-%d %H:%M")
        label = filename or ws_dir.name
        msg = f"docs(lipitex): save {label} ({ts})"
        c = _run("commit", "-m", msg)
        if c.returncode != 0:
            err = (c.stderr or c.stdout).strip()
            return {"ok": False, "synced": False, "message": f"本機提交失敗：{err[:180]}"}
        committed = True

    # 3. Push to origin when remote is configured
    if has_remote:
        push_p = _run("push", "origin", branch)
        if push_p.returncode != 0:
            # Retry once with pull --rebase in case another device pushed right before
            _run("pull", "--rebase", "--autostash", "origin", branch)
            push_p = _run("push", "origin", branch)
            if push_p.returncode != 0:
                err = (push_p.stderr or push_p.stdout).strip()
                return {"ok": False, "synced": False, "message": f"推送至 GitHub 雲端失敗：{err[:180]}"}
        pushed = True

    sha = _run("rev-parse", "--short", "HEAD").stdout.strip()
    if committed and pushed:
        summary = f"已儲存並同步至 GitHub 雲端（{sha}）"
    elif committed:
        summary = f"已儲存並記錄版本（本機 {sha}）"
    elif pushed:
        summary = f"雲端已是最新狀態（{sha}）"
    else:
        summary = f"內容無新變更（{sha}）"
    return {
        "ok": True,
        "synced": True,
        "pulled": pulled,
        "committed": committed,
        "pushed": pushed,
        "commit": sha,
        "message": summary,
    }


def inspect_workspace_summary(ws_dir: Path, *, builtin: bool = False) -> Dict[str, Any]:
    """Return metadata card info for a paper workspace folder."""
    ws_resolved = ws_dir.resolve()
    tex_files = [
        p for p in ws_resolved.rglob("*.tex")
        if not any(part.startswith(".") for part in p.relative_to(ws_resolved).parts)
    ]
    latest_mtime = 0.0
    for p in tex_files[:40]:
        try:
            mt = p.stat().st_mtime
            if mt > latest_mtime:
                latest_mtime = mt
        except OSError:
            pass
    if latest_mtime == 0.0 and ws_resolved.exists():
        try:
            latest_mtime = ws_resolved.stat().st_mtime
        except OSError:
            pass

    meta = list_workspace_tex_files(ws_resolved)
    git_info = get_workspace_git_status(ws_resolved) if not builtin else {"available": False, "hasRemote": False}
    return {
        "path": str(ws_resolved),
        "name": ws_resolved.name,
        "title": "內建範例工作區" if builtin else _extract_workspace_title(ws_resolved),
        "fileCount": len(meta["files"]),
        "hasPdf": meta["hasPdf"],
        "defaultProfile": meta["defaultProfile"],
        "mtimeMs": int(latest_mtime * 1000),
        "builtin": builtin,
        "cloudSync": bool(git_info.get("available") and git_info.get("hasRemote")),
    }


def list_discovered_workspaces() -> Dict[str, Any]:
    """Discover active, recent, local papers-library, and built-in workspaces."""
    active = get_workspace_dir().resolve()
    cfg = load_studio_config()
    seen: set[str] = set()
    items: list[Dict[str, Any]] = []

    def _add(p: Path, *, builtin: bool = False) -> None:
        try:
            resolved = p.resolve()
        except OSError:
            return
        key = str(resolved)
        if key in seen or not resolved.is_dir():
            return
        seen.add(key)
        items.append(inspect_workspace_summary(resolved, builtin=builtin))

    # 1. Active workspace first (unless it is the built-in demo dir)
    if active != WORKSPACE_DIR.resolve():
        _add(active, builtin=False)

    # 2. Recent workspaces saved locally
    for raw in cfg.get("recentWorkspaces", []):
        if isinstance(raw, str):
            p = Path(raw).expanduser()
            if p.resolve() != WORKSPACE_DIR.resolve():
                _add(p, builtin=False)

    # 3. Auto-discover paper folders inside ~/Documents/LipiTeX-Papers/papers and data/papers
    for papers_root in (Path.home() / "Documents" / "LipiTeX-Papers" / "papers", LOCAL_PAPERS_DIR):
        if papers_root.is_dir():
            for child in sorted(papers_root.iterdir()):
                if child.is_dir() and not child.name.startswith(".") and any(child.glob("*.tex")):
                    _add(child, builtin=False)

    # 4. Bundled default workspace last
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    _add(WORKSPACE_DIR, builtin=True)

    return {
        "activeWorkspace": str(active),
        "workspaces": items,
    }


def pick_local_folder(prompt: str = "選擇您的論文資料夾（含 .tex 檔案）") -> Optional[str]:
    """Open a native OS folder chooser (macOS Finder via osascript)."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        safe_prompt = prompt.replace('"', "")
        script = f'POSIX path of (choose folder with prompt "{safe_prompt}")'
        proc = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        return None
    return None


# =============================================================================
# Markdown & Obsidian Vault Discovery, Editing, Asset Serving & GitHub Sync
# =============================================================================

_OBSIDIAN_IGNORE_DIRS = {".git", ".obsidian", ".trash", "node_modules", "__pycache__"}


def discover_obsidian_vaults() -> list[Path]:
    """Read local Obsidian app config (macOS/Linux) to discover existing vaults safely."""
    candidates = [
        Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json",
        Path.home() / ".config" / "obsidian" / "obsidian.json",
    ]
    found: list[Path] = []
    seen: set[str] = set()
    for cfg_file in candidates:
        if not cfg_file.is_file():
            continue
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        vaults = data.get("vaults") if isinstance(data, dict) else None
        if not isinstance(vaults, dict):
            continue
        for entry in vaults.values():
            raw_path = entry.get("path") if isinstance(entry, dict) else None
            if not isinstance(raw_path, str):
                continue
            p = Path(raw_path).expanduser()
            if p.is_dir():
                key = str(p.resolve())
                if key not in seen:
                    seen.add(key)
                    found.append(p.resolve())
    return found


def _ensure_fallback_notes_dir() -> Path:
    LOCAL_NOTES_DIR.mkdir(parents=True, exist_ok=True)
    welcome = LOCAL_NOTES_DIR / "Welcome.md"
    if not any(LOCAL_NOTES_DIR.glob("*.md")):
        welcome.write_text(
            "---\ntags: [lipitex, philology]\n---\n\n"
            "# LipiTeX Markdown 筆記區\n\n"
            "支援 **Obsidian 雙鏈** `[[筆記名稱]]`、Callouts、表格、藏文 བོད་སྐད་དུ།、西夏文 𗴂𗹭、梵文 प्रज्ञा 與 Leipzig `gloss` 語法塊。\n\n"
            "> [!TIP] 跨設備雲端同步\n"
            "> 開啟任意已連結私人 GitHub 倉庫的 Obsidian 筆記庫，點擊上方「儲存並同步」即可在 Mac Mini 與 macOS 之間同步。\n",
            encoding="utf-8",
        )
    return LOCAL_NOTES_DIR.resolve()


def get_markdown_vault_dir() -> Path:
    """Resolve active Markdown / Obsidian vault directory."""
    env_vault = os.environ.get("LIPITEX_MD_VAULT", "").strip()
    if env_vault:
        p = Path(env_vault).expanduser().resolve()
        if p.is_dir():
            return p
    cfg_vault = str(load_studio_config().get("mdVault", "")).strip()
    if cfg_vault:
        p = Path(cfg_vault).expanduser().resolve()
        if p.is_dir():
            return p
    discovered = discover_obsidian_vaults()
    if discovered:
        return discovered[0]
    return _ensure_fallback_notes_dir()


def set_active_md_vault(folder_path: str) -> Path:
    """Switch active Markdown / Obsidian vault and remember it in recentMdVaults."""
    p = Path(folder_path).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"Directory does not exist: {folder_path}")
    cfg = load_studio_config()
    recent = [str(Path(x).expanduser().resolve()) for x in cfg.get("recentMdVaults", []) if isinstance(x, str)]
    p_str = str(p)
    recent = [p_str] + [x for x in recent if x != p_str]
    cfg["mdVault"] = p_str
    cfg["recentMdVaults"] = recent[:12]
    save_studio_config(cfg)
    return p


def _iter_md_files(vault_dir: Path) -> list[Path]:
    """Return all non-hidden `.md` files inside `vault_dir`."""
    root = vault_dir.resolve()
    files: list[Path] = []
    for p in root.rglob("*.md"):
        try:
            rel_parts = p.relative_to(root).parts
        except ValueError:
            continue
        if any(part.startswith(".") or part in _OBSIDIAN_IGNORE_DIRS for part in rel_parts):
            continue
        if p.is_file():
            files.append(p)
    return files


def inspect_md_vault_summary(vault_dir: Path, *, builtin: bool = False) -> Dict[str, Any]:
    """Return launchpad card metadata for a Markdown / Obsidian vault."""
    root = vault_dir.resolve()
    md_files = _iter_md_files(root)
    latest_mtime = 0.0
    for p in md_files[:120]:
        try:
            mt = p.stat().st_mtime
            if mt > latest_mtime:
                latest_mtime = mt
        except OSError:
            pass
    git_info = get_workspace_git_status(root) if not builtin else {"available": False, "hasRemote": False}
    return {
        "path": str(root),
        "name": "內建 Markdown 筆記範例" if builtin else root.name,
        "mdCount": len(md_files),
        "isObsidian": (root / ".obsidian").is_dir(),
        "cloudSync": bool(git_info.get("available") and git_info.get("hasRemote")),
        "gitBranch": git_info.get("branch"),
        "dirtyCount": git_info.get("dirtyCount", 0),
        "mtimeMs": int(latest_mtime * 1000),
        "builtin": builtin,
    }


def list_discovered_md_vaults() -> Dict[str, Any]:
    """Discover active, recent, local Obsidian vaults, and fallback notes directory."""
    active = get_markdown_vault_dir().resolve()
    cfg = load_studio_config()
    seen: set[str] = set()
    items: list[Dict[str, Any]] = []
    fallback_dir = LOCAL_NOTES_DIR.resolve()

    def _add(p: Path, *, builtin: bool = False) -> None:
        try:
            resolved = p.resolve()
        except OSError:
            return
        key = str(resolved)
        if key in seen or not resolved.is_dir():
            return
        seen.add(key)
        items.append(inspect_md_vault_summary(resolved, builtin=builtin))

    if active != fallback_dir:
        _add(active, builtin=False)
    for raw in cfg.get("recentMdVaults", []):
        if isinstance(raw, str):
            p = Path(raw).expanduser()
            if p.is_dir() and p.resolve() != fallback_dir:
                _add(p, builtin=False)
    for ob_dir in discover_obsidian_vaults():
        if ob_dir != fallback_dir:
            _add(ob_dir, builtin=False)
    if not items or active == fallback_dir:
        _ensure_fallback_notes_dir()
        _add(fallback_dir, builtin=True)

    return {
        "activeVault": str(active),
        "vaults": items,
    }


def _iter_md_folders(vault_dir: Path) -> list[str]:
    """Return sorted relative POSIX paths of all non-hidden folders inside `vault_dir`."""
    root = vault_dir.resolve()
    folders: list[str] = []
    if not root.is_dir():
        return folders
    for p in root.rglob("*"):
        if not p.is_dir():
            continue
        try:
            rel_parts = p.relative_to(root).parts
        except ValueError:
            continue
        if any(part.startswith(".") or part in _OBSIDIAN_IGNORE_DIRS for part in rel_parts):
            continue
        folders.append(p.relative_to(root).as_posix())
    folders.sort(key=lambda s: s.lower())
    return folders


def _validate_md_rel_segments(rel_path: str) -> str:
    clean = (rel_path or "").strip().replace("\\", "/").strip("/")
    if not clean:
        raise ValueError("路徑不可為空")
    parts = [p for p in clean.split("/") if p]
    if any(p in (".", "..") or p.startswith(".") for p in parts):
        raise ValueError("不允許操作隱藏或系統路徑（如 .obsidian / .git）")
    return "/".join(parts)


def create_md_folder(vault_dir: Path, rel_folder: str) -> Dict[str, Any]:
    """Safely create a folder inside `vault_dir`."""
    root = vault_dir.resolve()
    clean = _validate_md_rel_segments(rel_folder)
    target = _safe_workspace_file(root, clean)
    if target.is_file():
        raise ValueError(f"已存在同名檔案：{clean}")
    target.mkdir(parents=True, exist_ok=True)
    rel_norm = target.relative_to(root).as_posix()
    return {"ok": True, "folder": rel_norm, "meta": list_md_vault_files(root)}


def _update_vault_wikilinks_on_rename(vault_dir: Path, old_stem: str, new_stem: str) -> int:
    """Update `[[old_stem]]` / `[[old_stem|alias]]` / `[[old_stem#h]]` references across `.md` notes."""
    if not old_stem or not new_stem or old_stem == new_stem:
        return 0
    pattern = re.compile(r"\[\[" + re.escape(old_stem) + r"([|#][^\]]*)?\]\]")
    updated_files = 0
    for md_path in _iter_md_files(vault_dir):
        try:
            raw = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        replaced, n = pattern.subn(lambda m: f"[[{new_stem}{m.group(1) or ''}]]", raw)
        if n > 0 and replaced != raw:
            try:
                md_path.write_text(replaced, encoding="utf-8")
                updated_files += 1
            except OSError:
                pass
    return updated_files


def rename_or_move_md_item(
    vault_dir: Path,
    old_rel: str,
    new_rel: str,
    *,
    is_folder: bool = False,
    update_links: bool = True,
) -> Dict[str, Any]:
    """Safely rename or move a note or folder inside `vault_dir`."""
    root = vault_dir.resolve()
    old_clean = _validate_md_rel_segments(old_rel)
    new_clean = _validate_md_rel_segments(new_rel)
    if not is_folder and not new_clean.lower().endswith(".md"):
        new_clean += ".md"

    src = _safe_workspace_file(root, old_clean)
    dst = _safe_workspace_file(root, new_clean)

    if is_folder:
        if not src.is_dir():
            raise ValueError(f"找不到資料夾：{old_clean}")
        try:
            dst.relative_to(src)
            raise ValueError("無法將資料夾移入自身子目錄")
        except ValueError as exc:
            if "無法將資料夾移入自身子目錄" in str(exc):
                raise
    else:
        if not src.is_file():
            raise ValueError(f"找不到筆記：{old_clean}")

    if src == dst:
        return {"ok": True, "oldPath": old_clean, "newPath": new_clean, "updatedLinks": 0, "meta": list_md_vault_files(root)}

    case_only = old_clean.lower() == new_clean.lower()
    if dst.exists() and not case_only:
        raise ValueError(f"目標路徑已存在：{new_clean}")

    dst.parent.mkdir(parents=True, exist_ok=True)
    if case_only:
        tmp = src.with_name(f".__lipitex_ren_{int(time.time() * 1000)}_{src.name}")
        src.rename(tmp)
        tmp.rename(dst)
    else:
        shutil.move(str(src), str(dst))

    updated_links = 0
    if not is_folder and update_links and src.stem != dst.stem:
        updated_links = _update_vault_wikilinks_on_rename(root, src.stem, dst.stem)

    rel_new = dst.relative_to(root).as_posix()
    return {
        "ok": True,
        "oldPath": old_clean,
        "newPath": rel_new,
        "isFolder": is_folder,
        "updatedLinks": updated_links,
        "meta": list_md_vault_files(root),
    }


def trash_md_item(vault_dir: Path, rel_path: str, *, is_folder: bool = False) -> Dict[str, Any]:
    """Move a note or folder safely into `.trash/` inside `vault_dir` (Obsidian-compatible)."""
    root = vault_dir.resolve()
    clean = _validate_md_rel_segments(rel_path)
    src = _safe_workspace_file(root, clean)
    if is_folder and not src.is_dir():
        raise ValueError(f"找不到資料夾：{clean}")
    if not is_folder and not src.is_file():
        raise ValueError(f"找不到筆記：{clean}")

    trash_dir = root / ".trash"
    trash_dir.mkdir(parents=True, exist_ok=True)
    dest = trash_dir / src.name
    if dest.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = trash_dir / f"{src.stem}-{stamp}{src.suffix}"
    shutil.move(str(src), str(dest))
    return {
        "ok": True,
        "trashed": clean,
        "isFolder": is_folder,
        "meta": list_md_vault_files(root),
    }


def list_md_vault_files(vault_dir: Path) -> Dict[str, Any]:
    """List `.md` notes and folders inside `vault_dir` with GitHub sync status."""
    root = vault_dir.resolve()
    md_paths = _iter_md_files(root)
    folders = _iter_md_folders(root)
    entries: list[Dict[str, Any]] = []
    for p in md_paths:
        rel = p.relative_to(root).as_posix()
        parent = p.parent.relative_to(root).as_posix()
        folder = "" if parent == "." else parent
        try:
            mt = int(p.stat().st_mtime * 1000)
        except OSError:
            mt = 0
        entries.append(
            {
                "path": rel,
                "name": p.stem,
                "folder": folder,
                "mtimeMs": mt,
            }
        )

    # Sort root notes first, then by folder name and filename
    entries.sort(key=lambda x: (0 if not x["folder"] else 1, x["folder"].lower(), x["name"].lower()))
    default_file = ""
    if entries:
        # Prefer most recently modified note as default opened note
        newest = max(entries, key=lambda x: x["mtimeMs"])
        default_file = newest["path"]

    git_info = get_workspace_git_status(root)
    return {
        "vaultPath": str(root),
        "vaultName": root.name,
        "isObsidian": (root / ".obsidian").is_dir(),
        "cloudSync": bool(git_info.get("available") and git_info.get("hasRemote")),
        "gitBranch": git_info.get("branch"),
        "dirtyCount": git_info.get("dirtyCount", 0),
        "files": entries,
        "folders": folders,
        "defaultFile": default_file,
    }


def resolve_md_asset(vault_dir: Path, ref: str) -> Optional[Path]:
    """Safely resolve a relative path or Obsidian `![[filename]]` asset inside `vault_dir`."""
    root = vault_dir.resolve()
    clean = (ref or "").strip().split("|", 1)[0].split("#", 1)[0].strip().lstrip("/")
    if not clean:
        return None
    # Direct relative path match
    try:
        direct = _safe_workspace_file(root, clean)
        if direct.is_file():
            return direct
    except ValueError:
        return None
    # Obsidian short-name lookup across vault subfolders
    target_name = Path(clean).name.lower()
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel_parts = p.relative_to(root).parts
        except ValueError:
            continue
        if any(part.startswith(".") or part in _OBSIDIAN_IGNORE_DIRS for part in rel_parts):
            continue
        if p.name.lower() == target_name:
            return p
    return None


def read_obsidian_vault_config(vault_dir: Path) -> Dict[str, Any]:
    """Read `.obsidian/appearance.json`, plugins, and enabled CSS snippets safely inside `vault_dir`."""
    root = vault_dir.resolve()
    ob_dir = root / ".obsidian"
    out: Dict[str, Any] = {
        "isObsidian": ob_dir.is_dir(),
        "appearance": {},
        "communityPlugins": [],
        "corePlugins": {},
        "snippets": [],
        "snippetsCss": "",
    }
    if not ob_dir.is_dir():
        return out

    def _load_json(name: str, default: Any) -> Any:
        p = ob_dir / name
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return default
        return default

    app_cfg = _load_json("appearance.json", {})
    if isinstance(app_cfg, dict):
        out["appearance"] = app_cfg
    comm = _load_json("community-plugins.json", [])
    if isinstance(comm, list):
        out["communityPlugins"] = [str(x) for x in comm if isinstance(x, str)]
    core = _load_json("core-plugins.json", {})
    if isinstance(core, dict):
        out["corePlugins"] = core

    enabled_snippets = app_cfg.get("enabledCssSnippets", []) if isinstance(app_cfg, dict) else []
    snippets_dir = (ob_dir / "snippets").resolve()
    css_parts: list[str] = []
    loaded_names: list[str] = []
    if snippets_dir.is_dir() and isinstance(enabled_snippets, list):
        for raw_name in enabled_snippets:
            if not isinstance(raw_name, str) or not raw_name.strip():
                continue
            fname = raw_name.strip()
            if not fname.endswith(".css"):
                fname += ".css"
            cand = (snippets_dir / Path(fname).name).resolve()
            if cand.parent == snippets_dir and cand.is_file():
                try:
                    css_txt = cand.read_text(encoding="utf-8", errors="replace")
                    css_parts.append(f"/* snippet: {cand.name} */\n{css_txt}")
                    loaded_names.append(cand.stem)
                except OSError:
                    pass
    out["snippets"] = loaded_names
    out["snippetsCss"] = "\n\n".join(css_parts)
    return out


def search_md_vault(vault_dir: Path, query: str, limit: int = 80) -> Dict[str, Any]:
    """Full-text search across all `.md` files in `vault_dir`."""
    q = (query or "").strip()
    if not q:
        return {"query": "", "results": [], "totalMatches": 0}
    q_low = q.lower()
    root = vault_dir.resolve()
    results: list[Dict[str, Any]] = []
    total = 0

    for p in _iter_md_files(root):
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        file_hits: list[Dict[str, Any]] = []
        for idx, line in enumerate(text.splitlines(), start=1):
            if q_low in line.lower():
                total += 1
                if len(file_hits) < 4:
                    file_hits.append({"line": idx, "text": line.strip()[:140]})
        if file_hits or q_low in p.stem.lower():
            results.append({"file": rel, "name": p.stem, "matches": file_hits})
            if len(results) >= limit:
                break

    results.sort(key=lambda r: (-len(r["matches"]), r["name"].lower()))
    return {"query": q, "results": results, "totalMatches": total}


def analyze_md_vault_links(vault_dir: Path, active_rel: str = "") -> Dict[str, Any]:
    """Compute backlinks for `active_rel`, outgoing links, and vault-wide tags."""
    root = vault_dir.resolve()
    active_stem = Path(active_rel).stem.lower() if active_rel else ""
    active_norm = active_rel.lower() if active_rel else ""
    active_no_ext = active_norm[:-3] if active_norm.endswith(".md") else active_norm

    backlinks: list[Dict[str, Any]] = []
    outgoing: list[str] = []
    tag_counts: Dict[str, int] = {}

    wiki_re = re.compile(r"(?<!!)\[\[([^\]|#]+)")
    tag_re = re.compile(r"(?:^|[\s(])#([A-Za-z0-9_\u4E00-\u9FFF\u0F00-\u0FFF/-]+)")

    for p in _iter_md_files(root):
        rel = p.relative_to(root).as_posix()
        rel_low = rel.lower()
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        fm = re.match(r"^---\n([\s\S]*?)\n---", text)
        if fm:
            for m in re.finditer(r"tags:\s*\[([^\]]+)\]", fm.group(1)):
                for t in m.group(1).split(","):
                    cleaned = t.strip().strip("\"'#")
                    if cleaned:
                        tag_counts[cleaned] = tag_counts.get(cleaned, 0) + 1
        for m in tag_re.finditer(text):
            t = m.group(1).strip("/")
            if t and not t.isdigit():
                tag_counts[t] = tag_counts.get(t, 0) + 1

        if rel_low == active_norm:
            seen_out: set[str] = set()
            for m in wiki_re.finditer(text):
                target = m.group(1).strip()
                if target and target not in seen_out:
                    seen_out.add(target)
                    outgoing.append(target)
            continue

        if active_stem:
            for idx, line in enumerate(text.splitlines(), start=1):
                matched_line = False
                for m in wiki_re.finditer(line):
                    tgt = m.group(1).strip().lower()
                    if tgt == active_stem or tgt == active_no_ext or tgt == active_norm:
                        matched_line = True
                        break
                if matched_line:
                    backlinks.append({"file": rel, "name": p.stem, "line": idx, "excerpt": line.strip()[:120]})
                    break

    tags_sorted = sorted(
        [{"tag": k, "count": v} for k, v in tag_counts.items()],
        key=lambda x: (-x["count"], x["tag"].lower()),
    )[:80]

    return {
        "file": active_rel,
        "backlinks": backlinks[:80],
        "outgoing": outgoing[:80],
        "tags": tags_sorted,
    }


def get_workspace_dir() -> Path:
    """Resolve active workspace directory (env override -> local config -> bundled workspace)."""
    env_ws = os.environ.get("LIPITEX_WORKSPACE", "").strip()
    if env_ws:
        p = Path(env_ws).expanduser().resolve()
        if p.is_dir():
            return p
    cfg_ws = str(load_studio_config().get("workspace", "")).strip()
    if cfg_ws:
        p = Path(cfg_ws).expanduser().resolve()
        if p.is_dir():
            return p
    return WORKSPACE_DIR


def _safe_workspace_file(ws_dir: Path, rel_path: str) -> Path:
    """Resolve a relative path strictly inside ws_dir to prevent directory traversal."""
    ws_resolved = ws_dir.resolve()
    clean = (rel_path or "main.tex").lstrip("/").strip() or "main.tex"
    target = (ws_resolved / clean).resolve()
    if ws_resolved not in target.parents and target != ws_resolved:
        raise ValueError("Path escapes active workspace")
    return target


def _extract_tex_label(path: Path, rel: str) -> str:
    """Derive a human-readable chapter/file label from the first heading or comment."""
    try:
        head = path.read_text(encoding="utf-8", errors="replace")[:900]
    except OSError:
        return rel
    for pat in (
        r"\\thesischapter(?:inline)?\{(?:\\textbf\{)?([^{}]+)",
        r"\\(?:section|hmstsection\{[^{}]*\})\{([^{}]+)",
        r"^%\s*[^\n—-]*[—-]\s*(.+)$",
    ):
        m = re.search(pat, head, re.MULTILINE)
        if m:
            title = re.sub(r"\\[a-zA-Z]+\{([^{}]*)\}", r"\1", m.group(1)).strip()
            title = re.sub(r"\s+", " ", title)
            if title and len(title) <= 44:
                return f"{title} ({path.name})"
    return rel


def _classify_tex_group(rel: str) -> str:
    """Classify a workspace .tex file into front, body, back, or config."""
    low = rel.lower()
    name = Path(low).name
    if name in ("main.tex", "preamble.tex") or "preamble" in name or "config" in name:
        return "config"
    if low.startswith("frontmatter/") or any(k in name for k in ("cover", "abstract", "integrity", "titlepage")):
        return "front"
    if any(k in name for k in ("reference", "bib", "appendix", "acknowledg", "glossary", "abbrev")):
        return "back"
    return "body"


def list_workspace_tex_files(ws_dir: Path) -> Dict[str, Any]:
    """List workspace .tex files ordered by master main.tex \\input{} order."""
    ws_resolved = ws_dir.resolve()
    main_tex = ws_resolved / "main.tex"
    ordered_rels: list[str] = []
    seen: set[str] = set()

    if main_tex.is_file():
        ordered_rels.append("main.tex")
        seen.add("main.tex")
        main_txt = main_tex.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"\\(?:input|include)\{([^{}]+)\}", main_txt):
            ref = m.group(1).strip()
            if not ref.endswith(".tex"):
                ref += ".tex"
            cand = ws_resolved / ref
            if cand.is_file() and ref not in seen:
                ordered_rels.append(ref)
                seen.add(ref)

    for p in sorted(ws_resolved.rglob("*.tex")):
        rel = p.relative_to(ws_resolved).as_posix()
        if p.stem == CHAPTER_PREVIEW_STEM:
            continue
        if rel not in seen and not any(part.startswith(".") for part in p.relative_to(ws_resolved).parts):
            ordered_rels.append(rel)
            seen.add(rel)

    files = [
        {"path": rel, "label": _extract_tex_label(ws_resolved / rel, rel), "group": _classify_tex_group(rel)}
        for rel in ordered_rels
    ]

    # If main.tex is a multi-file master wrapper, open the first content section by default
    default_file = "main.tex"
    cfg_default = str(load_studio_config().get("defaultFile", "")).strip()
    if cfg_default and cfg_default in seen:
        default_file = cfg_default
    elif len(ordered_rels) > 1:
        body_files = [f["path"] for f in files if f["group"] == "body"]
        if body_files:
            default_file = body_files[0]

    cfg_profile = str(load_studio_config().get("defaultProfile", "")).strip()
    if cfg_profile not in ("hmst-en", "hmst-zh"):
        # Auto-detect Chinese-dominant default file -> hmst-zh
        default_path = ws_resolved / default_file
        if default_path.is_file():
            sample = default_path.read_text(encoding="utf-8", errors="replace")[:4000]
            cjk_cnt = len(re.findall(r"[\u4E00-\u9FFF]", sample))
            cfg_profile = "hmst-zh" if cjk_cnt >= 60 else "hmst-en"
        else:
            cfg_profile = "hmst-en"

    git_info = get_workspace_git_status(ws_resolved)
    pdf_file = ws_resolved / "main.pdf"
    return {
        "workspacePath": str(ws_resolved),
        "workspaceName": ws_resolved.name,
        "workspaceTitle": _extract_workspace_title(ws_resolved),
        "files": files,
        "defaultFile": default_file,
        "defaultProfile": cfg_profile,
        "hasPdf": pdf_file.is_file(),
        "hasSyncTex": pdf_file.is_file() and find_synctex_file(pdf_file) is not None,
        "cloudSync": bool(git_info.get("available") and git_info.get("hasRemote")),
        "gitBranch": git_info.get("branch"),
    }


def extract_workspace_symbols(ws_dir: Path) -> Dict[str, Any]:
    """Scan workspace `.tex` and `.bib` files for \\label, \\cite/bib keys, and custom macros."""
    ws_resolved = ws_dir.resolve()
    labels: list[Dict[str, Any]] = []
    citations: list[Dict[str, str]] = []
    macros: list[str] = []
    seen_labels: set[str] = set()
    seen_cites: set[str] = set()
    seen_macros: set[str] = set()

    for p in sorted(ws_resolved.rglob("*.tex"))[:60]:
        if p.stem == CHAPTER_PREVIEW_STEM or any(part.startswith(".") for part in p.relative_to(ws_resolved).parts):
            continue
        rel = p.relative_to(ws_resolved).as_posix()
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for ln_no, line in enumerate(text.splitlines(), start=1):
            for m in re.finditer(r"\\label\{([^{}]+)\}", line):
                name = m.group(1).strip()
                if name and name not in seen_labels:
                    seen_labels.add(name)
                    labels.append({"name": name, "file": rel, "line": ln_no})
            for m in re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}", line):
                key = m.group(1).strip()
                if key and key not in seen_cites:
                    seen_cites.add(key)
                    citations.append({"key": key, "detail": rel})
            for m in re.finditer(r"\\(?:newcommand|renewcommand|DeclareRobustCommand)\*?\{\\([A-Za-z]+)\}", line):
                cmd = "\\" + m.group(1)
                if cmd not in seen_macros:
                    seen_macros.add(cmd)
                    macros.append(cmd)
        # Also extract HMST bibliography entries (\hmstbibentry{Author}{Year}{...})
        for m in re.finditer(r"\\hmstbibentry\{([^{}]+)\}\{([^{}]+)\}", text):
            author = m.group(1).strip()
            year = m.group(2).strip()
            key = f"{author} {year}"
            if key not in seen_cites:
                seen_cites.add(key)
                citations.append({"key": key, "author": author, "year": year, "detail": f"HMST ({rel})"})

    for p in sorted(ws_resolved.rglob("*.bib"))[:20]:
        if any(part.startswith(".") for part in p.relative_to(ws_resolved).parts):
            continue
        try:
            btxt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in re.finditer(r"@\w+\s*\{\s*([^,\s]+)\s*,", btxt):
            key = m.group(1).strip()
            if key and key not in seen_cites:
                seen_cites.add(key)
                citations.append({"key": key, "detail": p.name})

    return {
        "labels": labels[:200],
        "citations": citations[:200],
        "macros": macros[:120],
    }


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


def _escape_plain_tex(segment: str) -> str:
    """Escape common LaTeX special chars in plain prose without double-escaping."""
    out = segment
    out = re.sub(r"(?<!\\)&", r"\\&", out)
    out = re.sub(r"(?<!\\)%", r"\\%", out)
    out = re.sub(r"(?<!\\)#", r"\\#", out)
    out = re.sub(r"(?<!\\)_", r"\\_", out)
    return out


def _auto_tag_scripts(text: str) -> str:
    """Wrap raw Tibetan, Tangut, and Devanagari runs in semantic LipiTeX macros."""
    # Preserve existing LipiTeX macro invocations and footnotes while tagging raw text
    token_re = re.compile(
        r"(\\(?:tib|tangut|xixia|skt|iast|zh|footnote|section|subsection|hmst\w+)\{[^{}]*\})"
    )
    tib_re = re.compile(r"([\u0F00-\u0FFF]+(?:[ \t]+[\u0F00-\u0FFF]+)*)")
    tangut_re = re.compile(r"([\U00017000-\U00018AFF\U00018D00-\U00018D7F]+)")
    deva_re = re.compile(r"([\u0900-\u097F]+(?:[ \t]+[\u0900-\u097F]+)*)")

    parts = token_re.split(text)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
            continue
        seg = _escape_plain_tex(part)
        seg = tib_re.sub(lambda m: f"\\tib{{{m.group(1)}}}", seg)
        seg = tangut_re.sub(lambda m: f"\\tangut{{{m.group(1)}}}", seg)
        seg = deva_re.sub(lambda m: f"\\skt{{{m.group(1)}}}", seg)
        out.append(seg)
    return "".join(out)


def wrap_plain_text_to_tex(
    body_text: str,
    *,
    title: str = "Untitled Paper",
    author: str = "",
    affiliation: str = "",
    abstract: str = "",
    style: str = "hmst-zh",
) -> str:
    """Convert plain text or imported Word text into a ready-to-compile LipiTeX document."""
    raw = (body_text or "").strip()
    if "\\documentclass" in raw:
        return raw

    formatted_lines: list[str] = []
    sec_num = 0
    for block in re.split(r"\n{2,}", raw) if raw else []:
        b = block.strip()
        if not b:
            continue
        if b.startswith("## "):
            heading = _auto_tag_scripts(b[3:].strip())
            formatted_lines.append(f"\\subsection{{{heading}}}")
        elif b.startswith("# "):
            sec_num += 1
            heading = _auto_tag_scripts(b[2:].strip())
            if style == "hmst-en":
                formatted_lines.append(f"\\hmstsection{{{sec_num}}}{{{heading}}}")
            else:
                formatted_lines.append(f"\\section{{{heading}}}")
        else:
            formatted_lines.append(_auto_tag_scripts(b))

    body = "\n\n".join(formatted_lines) or "在此開始輸入正文內容。按 Enter 兩次即可換段。"
    safe_title = _auto_tag_scripts(title.strip() or "Untitled Paper")
    safe_author = _auto_tag_scripts(author.strip())
    safe_affil = _auto_tag_scripts(affiliation.strip())
    safe_abs = _auto_tag_scripts(abstract.strip())

    if style == "uhh-ma":
        tpl_path = TEMPLATES_DIR / "uhh-ma-thesis" / "main.tex"
        if tpl_path.is_file():
            tpl_txt = tpl_path.read_text(encoding="utf-8")
            tpl_txt = re.sub(
                r"(\\newcommand\{\\uhhThesisTitle\}\{)[^{}]*(\})",
                lambda m: f"{m.group(1)}{safe_title}{m.group(2)}",
                tpl_txt,
                count=1,
            )
            if safe_author:
                tpl_txt = re.sub(
                    r"(\\newcommand\{\\uhhAuthor\}\{)[^{}]*(\})",
                    lambda m: f"{m.group(1)}{safe_author}{m.group(2)}",
                    tpl_txt,
                    count=1,
                )
            if safe_affil:
                tpl_txt = re.sub(
                    r"(\\newcommand\{\\uhhDepartment\}\{)[^{}]*(\})",
                    lambda m: f"{m.group(1)}{safe_affil}{m.group(2)}",
                    tpl_txt,
                    count=1,
                )
            if safe_abs:
                tpl_txt = re.sub(
                    r"(\\addcontentsline\{toc\}\{chapter\}\{Abstract / Zusammenfassung\}\n\n)[\s\S]*?(\n\n\\vspace\{1\.0em\})",
                    lambda m: f"{m.group(1)}{safe_abs}{m.group(2)}",
                    tpl_txt,
                    count=1,
                )
            if raw:
                chapter_lines: list[str] = []
                for block in re.split(r"\n{2,}", raw):
                    b = block.strip()
                    if not b:
                        continue
                    if b.startswith("## "):
                        chapter_lines.append(f"\\section{{{_auto_tag_scripts(b[3:].strip())}}}")
                    elif b.startswith("# "):
                        chapter_lines.append(f"\\chapter{{{_auto_tag_scripts(b[2:].strip())}}}")
                    else:
                        chapter_lines.append(_auto_tag_scripts(b))
                custom_body = "\n\n".join(chapter_lines)
                if custom_body:
                    if "\\chapter{" not in custom_body:
                        custom_body = "\\chapter{Introduction}\n\n" + custom_body
                    tpl_txt = re.sub(
                        r"(\\pagenumbering\{arabic\}\n\n)[\s\S]*?(\n\n% =+\n% BACKMATTER)",
                        lambda m: f"{m.group(1)}{custom_body}{m.group(2)}",
                        tpl_txt,
                        count=1,
                    )
            return tpl_txt

    if style == "hmst-en":
        author_line = safe_author + (f" ({safe_affil})" if safe_affil else "")
        abs_block = f"\\hmstprologue\n{safe_abs}\n\n" if safe_abs else ""
        return (
            "% !TEX program = lualatex\n"
            "\\documentclass[12pt,a4paper,twoside]{article}\n"
            "\\usepackage[margin=2.6cm]{geometry}\n"
            "\\usepackage[colorlinks=true,linkcolor=black,citecolor=black,urlcolor=black]{hyperref}\n"
            "\\usepackage[mainlang=english]{lipitex}\n"
            "\\usepackage[perpage=true,appmarkstyle=plain]{lipitex-crit}\n"
            "\\usepackage{lipitex-hmst}\n\n"
            f"\\hmstshorttitle{{{safe_title}}}\n\n"
            "\\begin{document}\n"
            "\\thispagestyle{hmstfirst}\n\n"
            "\\begin{center}\n"
            f"  {{\\large\\bfseries {safe_title}}}\\par\n"
            + (f"  \\vspace{{0.5em}}\n  {{\\normalsize {author_line}}}\\par\n" if author_line else "")
            + "  \\vspace{1.0em}\n"
            "\\end{center}\n\n"
            + abs_block
            + body
            + "\n\n\\end{document}\n"
        )

    mainlang = "english"
    author_cmd = safe_author + (f" \\\\ \\small {safe_affil}" if safe_affil else "")
    abs_block = f"\\begin{{abstract}}\n{safe_abs}\n\\end{{abstract}}\n\n" if safe_abs else ""
    return (
        "% !TEX program = lualatex\n"
        f"\\documentclass[mainlang={mainlang}]{{lipitex-article}}\n\n"
        f"\\title{{{safe_title}}}\n"
        + (f"\\author{{{author_cmd}}}\n" if author_cmd else "\\author{}\n")
        + "\\date{\\today}\n\n"
        "\\begin{document}\n"
        "\\maketitle\n\n"
        + abs_block
        + body
        + "\n\n\\end{document}\n"
    )


def diagnose_build_log(log_text: str) -> list[Dict[str, Any]]:
    """Translate cryptic TeX log errors into beginner-friendly Chinese guidance."""
    hints: list[Dict[str, Any]] = []
    if not log_text:
        return hints

    lines = log_text.splitlines()
    for idx, line in enumerate(lines):
        if not line.startswith("! "):
            continue
        err = line[2:].strip()
        line_no: Optional[int] = None
        for nxt in lines[idx + 1 : idx + 6]:
            m = re.match(r"l\.(\d+)\b", nxt.strip())
            if m:
                line_no = int(m.group(1))
                break

        if "Undefined control sequence" in err:
            cmd = ""
            if idx + 1 < len(lines):
                m_cmd = re.search(r"(\\[A-Za-z@]+)\s*$", lines[idx + 1])
                if m_cmd:
                    cmd = m_cmd.group(1)
            hints.append(
                {
                    "line": line_no,
                    "summary": f"使用了系統不認識的指令 {cmd or ''}".strip(),
                    "tip": "檢查是否拼錯了指令名稱（例如 \\tib、\\iast、\\tangut），或是忘了載入對應套件。",
                }
            )
        elif "Misplaced alignment tab character &" in err:
            hints.append(
                {
                    "line": line_no,
                    "summary": "正文中出現未轉義的「&」符號",
                    "tip": "在 LaTeX 裡「&」保留給表格分欄使用；若要在正文寫 &，請改成 \\&。",
                }
            )
        elif "Missing $ inserted" in err or "Extra }" in err or "Missing } inserted" in err:
            hints.append(
                {
                    "line": line_no,
                    "summary": "大括號 { } 數量不對稱，或正文中含有底線「_」/ 上標「^」",
                    "tip": "檢查該行的大括號 { 與 } 是否成對；若正文中有底線 _，請改成 \\_。",
                }
            )
        elif "Runaway argument" in err or "File ended while scanning" in err:
            hints.append(
                {
                    "line": line_no,
                    "summary": "某個指令的大括號 { 忘了關閉 }",
                    "tip": "往上檢查最近使用的 \\section{...}、\\tib{...} 或 \\footnote{...}，補上缺少的右括號 }。",
                }
            )
        elif "cannot be found" in err or "font" in err.lower():
            hints.append(
                {
                    "line": line_no,
                    "summary": "找不到指定的字體檔案",
                    "tip": "請點擊右上角「⋯ → 系統環境診斷 (Doctor)」檢查系統已安裝的梵、藏、西夏與中文字體。",
                }
            )
        else:
            hints.append(
                {
                    "line": line_no,
                    "summary": err,
                    "tip": "可點擊行號跳至錯誤附近檢查語法，或展開下方原始紀錄查看細節。",
                }
            )
        if len(hints) >= 5:
            break
    return hints


def _ensure_workspace() -> Path:
    ws_dir = get_workspace_dir()
    ws_dir.mkdir(parents=True, exist_ok=True)
    main_tex = ws_dir / "main.tex"
    if not main_tex.is_file():
        src = TEMPLATES_DIR / "hmst-paper" / "main.tex"
        if not src.is_file():
            src = TEMPLATES_DIR / "philology-article" / "main.tex"
        if src.is_file():
            shutil.copy2(src, main_tex)
        else:
            main_tex.write_text(
                "\\documentclass{lipitex-article}\n\\begin{document}\nHello LipiTeX.\n\\end{document}\n",
                encoding="utf-8",
            )
    return main_tex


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
                raw = STUDIO_UI_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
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

            if path in ("/vendor/pdfjs/pdf.min.mjs", "/vendor/pdfjs/pdf.worker.min.mjs"):
                fname = Path(path).name
                asset = VENDOR_PDFJS_DIR / fname
                if asset.is_file():
                    raw = asset.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return

            if path == "/vendor/cm6/cm6.bundle.min.js":
                asset = VENDOR_CM6_DIR / "cm6.bundle.min.js"
                if asset.is_file():
                    raw = asset.read_bytes()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("Cache-Control", "public, max-age=86400")
                    self.end_headers()
                    self.wfile.write(raw)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return

            if path == "/api/symbols":
                _ensure_workspace()
                self._send_json(extract_workspace_symbols(get_workspace_dir()))
                return

            if path == "/api/md/vaults":
                self._send_json(list_discovered_md_vaults())
                return

            if path == "/api/md/files":
                vault_dir = get_markdown_vault_dir()
                self._send_json(list_md_vault_files(vault_dir))
                return

            if path == "/api/md/obsidian-config":
                vault_dir = get_markdown_vault_dir()
                self._send_json(read_obsidian_vault_config(vault_dir))
                return

            if path == "/api/md/search":
                vault_dir = get_markdown_vault_dir()
                qs = parse_qs(parsed.query)
                q = (qs.get("q") or [""])[0]
                self._send_json(search_md_vault(vault_dir, q))
                return

            if path == "/api/md/links":
                vault_dir = get_markdown_vault_dir()
                qs = parse_qs(parsed.query)
                rel_file = (qs.get("file") or [""])[0]
                self._send_json(analyze_md_vault_links(vault_dir, rel_file))
                return

            if path == "/api/md/note":
                vault_dir = get_markdown_vault_dir()
                qs = parse_qs(parsed.query)
                req_file = (qs.get("file") or [""])[0]
                if not req_file:
                    meta = list_md_vault_files(vault_dir)
                    req_file = meta.get("defaultFile", "")
                if not req_file:
                    self._send_json({"file": "", "content": "", "empty": True})
                    return
                try:
                    target = _safe_workspace_file(vault_dir, req_file)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                if not target.is_file():
                    self._send_json({"error": f"Note not found: {req_file}"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(
                    {
                        "file": target.relative_to(vault_dir.resolve()).as_posix(),
                        "name": target.stem,
                        "content": target.read_text(encoding="utf-8", errors="replace"),
                    }
                )
                return

            if path == "/api/md/asset":
                vault_dir = get_markdown_vault_dir()
                qs = parse_qs(parsed.query)
                ref = (qs.get("ref") or [""])[0]
                asset = resolve_md_asset(vault_dir, ref)
                if not asset or not asset.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                mime, _ = mimetypes.guess_type(str(asset))
                raw = asset.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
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

            if path == "/api/workspaces":
                self._send_json(list_discovered_workspaces())
                return

            if path == "/api/files":
                _ensure_workspace()
                ws_dir = get_workspace_dir()
                self._send_json(list_workspace_tex_files(ws_dir))
                return

            if path == "/api/workspace/new":
                body = self._read_json()
                title = str(body.get("title", "")).strip() or "Untitled Paper"
                style = str(body.get("style", "hmst-zh"))
                if style not in ("hmst-en", "hmst-zh"):
                    style = "hmst-zh"
                raw_content = str(body.get("content", ""))
                if "\\documentclass" in raw_content:
                    tex_content = raw_content
                else:
                    tex_content = wrap_plain_text_to_tex(
                        raw_content,
                        title=title,
                        author=str(body.get("author", "")),
                        affiliation=str(body.get("affiliation", "")),
                        abstract=str(body.get("abstract", "")),
                        style=style,
                    )
                folder_name = str(body.get("folderName", "")).strip()
                try:
                    new_ws = create_new_paper_workspace(title, tex_content, style=style, folder_name=folder_name)
                    self._send_json(
                        {
                            "ok": True,
                            "path": str(new_ws),
                            "content": tex_content,
                            "meta": list_workspace_tex_files(new_ws),
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/workspace":
                body = self._read_json()
                folder = str(body.get("path", "")).strip()
                if not folder:
                    self._send_json({"ok": False, "error": "Missing folder path"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    ws = set_active_workspace(folder)
                    _ensure_workspace()
                    self._send_json({"ok": True, "meta": list_workspace_tex_files(ws)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/pick-folder":
                chosen = pick_local_folder()
                if not chosen:
                    self._send_json({"ok": False, "cancelled": True})
                    return
                try:
                    ws = set_active_workspace(chosen)
                    _ensure_workspace()
                    self._send_json({"ok": True, "path": str(ws), "meta": list_workspace_tex_files(ws)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/workspace/sync":
                body = self._read_json()
                mode = str(body.get("mode", "both"))
                if mode not in ("pull", "push", "both"):
                    mode = "both"
                filename = str(body.get("filename", ""))
                ws_dir = get_workspace_dir()
                res = sync_workspace_git(ws_dir, mode=mode, filename=filename)
                self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/vault":
                body = self._read_json()
                folder = str(body.get("path", "")).strip()
                if not folder:
                    self._send_json({"ok": False, "error": "Missing vault path"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    vdir = set_active_md_vault(folder)
                    self._send_json({"ok": True, "meta": list_md_vault_files(vdir)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/pick-vault":
                chosen = pick_local_folder("選擇您的 Obsidian 或 Markdown 筆記庫資料夾")
                if not chosen:
                    self._send_json({"ok": False, "cancelled": True})
                    return
                try:
                    vdir = set_active_md_vault(chosen)
                    self._send_json({"ok": True, "path": str(vdir), "meta": list_md_vault_files(vdir)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/note":
                body = self._read_json()
                rel_file = str(body.get("file", "")).strip()
                content = str(body.get("content", ""))
                create_only = bool(body.get("create", False))
                if not rel_file:
                    self._send_json({"ok": False, "error": "Missing note filename"}, HTTPStatus.BAD_REQUEST)
                    return
                if not rel_file.lower().endswith(".md"):
                    rel_file += ".md"
                vault_dir = get_markdown_vault_dir()
                try:
                    target = _safe_workspace_file(vault_dir, rel_file)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                if create_only and target.exists():
                    self._send_json({"ok": False, "error": f"筆記已存在：{rel_file}"}, HTTPStatus.CONFLICT)
                    return
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                rel_norm = target.relative_to(vault_dir.resolve()).as_posix()
                self._send_json(
                    {
                        "ok": True,
                        "file": rel_norm,
                        "bytes": len(content.encode("utf-8")),
                        "meta": list_md_vault_files(vault_dir),
                    }
                )
                return

            if path == "/api/md/sync":
                body = self._read_json()
                mode = str(body.get("mode", "both"))
                if mode not in ("pull", "push", "both"):
                    mode = "both"
                filename = str(body.get("filename", ""))
                vault_dir = get_markdown_vault_dir()
                res = sync_workspace_git(vault_dir, mode=mode, filename=filename)
                if res.get("ok"):
                    res["meta"] = list_md_vault_files(vault_dir)
                self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/daily":
                vault_dir = get_markdown_vault_dir()
                today = time.strftime("%Y-%m-%d")
                rel_file = f"{today}.md"
                target = _safe_workspace_file(vault_dir, rel_file)
                created = False
                if not target.is_file():
                    target.write_text(
                        f"---\ndate: {today}\ntags: [daily]\n---\n\n# {today}\n\n",
                        encoding="utf-8",
                    )
                    created = True
                self._send_json(
                    {
                        "ok": True,
                        "file": rel_file,
                        "created": created,
                        "content": target.read_text(encoding="utf-8", errors="replace"),
                        "meta": list_md_vault_files(vault_dir),
                    }
                )
                return

            if path == "/api/document":
                _ensure_workspace()
                ws_dir = get_workspace_dir()
                meta = list_workspace_tex_files(ws_dir)
                qs = parse_qs(parsed.query)
                req_file = (qs.get("file") or [meta["defaultFile"]])[0]
                try:
                    target = _safe_workspace_file(ws_dir, req_file)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                if not target.is_file():
                    self._send_json({"error": f"File not found: {req_file}"}, HTTPStatus.NOT_FOUND)
                    return
                pdf_path = ws_dir / "main.pdf"
                self._send_json(
                    {
                        "file": target.relative_to(ws_dir.resolve()).as_posix(),
                        "content": target.read_text(encoding="utf-8", errors="replace"),
                        "hasPdf": pdf_path.is_file(),
                        "workspaceName": meta["workspaceName"],
                        "defaultProfile": meta["defaultProfile"],
                    }
                )
                return

            if path == "/api/lexicon":
                self._send_json(load_hmst_lexicon())
                return

            if path == "/api/template":
                qs = parse_qs(parsed.query)
                name = (qs.get("name") or [""])[0]
                if name not in ("uhh-ma-thesis", "hmst-paper", "philology-article", "sanskrit-edition", "minimal-multilingual"):
                    self._send_json({"error": "Unknown template"}, HTTPStatus.BAD_REQUEST)
                    return
                tpl = TEMPLATES_DIR / name / "main.tex"
                if not tpl.is_file():
                    self._send_json({"error": "Template missing"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"content": tpl.read_text(encoding="utf-8")})
                return

            if path == "/api/pdf":
                qs = parse_qs(parsed.query)
                is_scratch = (qs.get("scratch") or [""])[0] in ("1", "true", "yes")
                preview = (qs.get("preview") or [""])[0]
                pdf_dir = SCRATCH_DIR if is_scratch else get_workspace_dir()
                pdf_name = f"{CHAPTER_PREVIEW_STEM}.pdf" if (preview == "chapter" and not is_scratch) else "main.pdf"
                pdf_path = pdf_dir / pdf_name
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
                filename = str(body.get("filename", "main.tex"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                report = lint_text(content, filename=filename, profile=profile)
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

            if path == "/api/lint/report":
                body = self._read_json()
                content = str(body.get("content", ""))
                profile = str(body.get("profile", "hmst-en"))
                filename = str(body.get("filename", "main.tex"))
                if profile not in ("hmst-en", "hmst-zh"):
                    profile = "hmst-en"
                report = lint_text(content, filename=filename, profile=profile)
                self._send_json({"markdown": format_report_markdown(report)})
                return

            if path == "/api/lexicon":
                body = self._read_json()
                if not isinstance(body.get("entries"), list):
                    self._send_json({"ok": False, "error": "Invalid lexicon payload"}, HTTPStatus.BAD_REQUEST)
                    return
                save_user_lexicon(body)
                self._send_json({"ok": True, "count": len(body["entries"])})
                return

            if path == "/api/lexicon/reset":
                self._send_json(reset_user_lexicon())
                return

            if path == "/api/upload-docx":
                body = self._read_json()
                try:
                    raw_bytes = base64.b64decode(str(body.get("dataBase64", "")))
                    text = extract_docx_text(raw_bytes)
                    self._send_json({"ok": True, "content": text})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/translit":
                body = self._read_json()
                scheme = str(body.get("scheme", "hk"))
                text = str(body.get("text", ""))
                result = wylie_to_tibetan(text) if scheme == "wylie" else hk_to_iast(text)
                self._send_json({"result": result})
                return

            if path == "/api/workspace/new":
                body = self._read_json()
                title = str(body.get("title", "")).strip() or "Untitled Paper"
                style = str(body.get("style", "hmst-zh"))
                if style not in ("hmst-en", "hmst-zh"):
                    style = "hmst-zh"
                raw_content = str(body.get("content", ""))
                if "\\documentclass" in raw_content:
                    tex_content = raw_content
                else:
                    tex_content = wrap_plain_text_to_tex(
                        raw_content,
                        title=title,
                        author=str(body.get("author", "")),
                        affiliation=str(body.get("affiliation", "")),
                        abstract=str(body.get("abstract", "")),
                        style=style,
                    )
                folder_name = str(body.get("folderName", "")).strip()
                try:
                    new_ws = create_new_paper_workspace(title, tex_content, style=style, folder_name=folder_name)
                    self._send_json(
                        {
                            "ok": True,
                            "path": str(new_ws),
                            "content": tex_content,
                            "meta": list_workspace_tex_files(new_ws),
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/workspace":
                body = self._read_json()
                folder = str(body.get("path", "")).strip()
                if not folder:
                    self._send_json({"ok": False, "error": "Missing folder path"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    ws = set_active_workspace(folder)
                    _ensure_workspace()
                    self._send_json({"ok": True, "meta": list_workspace_tex_files(ws)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/pick-folder":
                chosen = pick_local_folder()
                if not chosen:
                    self._send_json({"ok": False, "cancelled": True})
                    return
                try:
                    ws = set_active_workspace(chosen)
                    _ensure_workspace()
                    self._send_json({"ok": True, "path": str(ws), "meta": list_workspace_tex_files(ws)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/workspace/sync":
                body = self._read_json()
                mode = str(body.get("mode", "both"))
                if mode not in ("pull", "push", "both"):
                    mode = "both"
                filename = str(body.get("filename", ""))
                ws_dir = get_workspace_dir()
                res = sync_workspace_git(ws_dir, mode=mode, filename=filename)
                self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/vault":
                body = self._read_json()
                folder = str(body.get("path", "")).strip()
                if not folder:
                    self._send_json({"ok": False, "error": "Missing vault path"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    vdir = set_active_md_vault(folder)
                    self._send_json({"ok": True, "meta": list_md_vault_files(vdir)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/pick-vault":
                chosen = pick_local_folder("選擇您的 Obsidian 或 Markdown 筆記庫資料夾")
                if not chosen:
                    self._send_json({"ok": False, "cancelled": True})
                    return
                try:
                    vdir = set_active_md_vault(chosen)
                    self._send_json({"ok": True, "path": str(vdir), "meta": list_md_vault_files(vdir)})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/note":
                body = self._read_json()
                rel_file = str(body.get("file", "")).strip()
                content = str(body.get("content", ""))
                create_only = bool(body.get("create", False))
                if not rel_file:
                    self._send_json({"ok": False, "error": "Missing note filename"}, HTTPStatus.BAD_REQUEST)
                    return
                if not rel_file.lower().endswith(".md"):
                    rel_file += ".md"
                vault_dir = get_markdown_vault_dir()
                try:
                    target = _safe_workspace_file(vault_dir, rel_file)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                if create_only and target.exists():
                    self._send_json({"ok": False, "error": f"筆記已存在：{rel_file}"}, HTTPStatus.CONFLICT)
                    return
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                rel_norm = target.relative_to(vault_dir.resolve()).as_posix()
                self._send_json(
                    {
                        "ok": True,
                        "file": rel_norm,
                        "bytes": len(content.encode("utf-8")),
                        "meta": list_md_vault_files(vault_dir),
                    }
                )
                return

            if path == "/api/md/sync":
                body = self._read_json()
                mode = str(body.get("mode", "both"))
                if mode not in ("pull", "push", "both"):
                    mode = "both"
                filename = str(body.get("filename", ""))
                vault_dir = get_markdown_vault_dir()
                res = sync_workspace_git(vault_dir, mode=mode, filename=filename)
                if res.get("ok"):
                    res["meta"] = list_md_vault_files(vault_dir)
                self._send_json(res, HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/daily":
                vault_dir = get_markdown_vault_dir()
                today = time.strftime("%Y-%m-%d")
                rel_file = f"{today}.md"
                target = _safe_workspace_file(vault_dir, rel_file)
                created = False
                if not target.is_file():
                    target.write_text(
                        f"---\ndate: {today}\ntags: [daily]\n---\n\n# {today}\n\n",
                        encoding="utf-8",
                    )
                    created = True
                self._send_json(
                    {
                        "ok": True,
                        "file": rel_file,
                        "created": created,
                        "content": target.read_text(encoding="utf-8", errors="replace"),
                        "meta": list_md_vault_files(vault_dir),
                    }
                )
                return

            if path == "/api/md/folder":
                body = self._read_json()
                rel_folder = str(body.get("path", "")).strip()
                vault_dir = get_markdown_vault_dir()
                try:
                    self._send_json(create_md_folder(vault_dir, rel_folder))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/rename":
                body = self._read_json()
                old_rel = str(body.get("oldPath", "")).strip()
                new_rel = str(body.get("newPath", "")).strip()
                is_folder = bool(body.get("isFolder", False))
                update_links = bool(body.get("updateLinks", True))
                vault_dir = get_markdown_vault_dir()
                try:
                    self._send_json(
                        rename_or_move_md_item(
                            vault_dir,
                            old_rel,
                            new_rel,
                            is_folder=is_folder,
                            update_links=update_links,
                        )
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/md/delete":
                body = self._read_json()
                rel_path = str(body.get("path", "")).strip()
                is_folder = bool(body.get("isFolder", False))
                vault_dir = get_markdown_vault_dir()
                try:
                    self._send_json(trash_md_item(vault_dir, rel_path, is_folder=is_folder))
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/document":
                body = self._read_json()
                content = str(body.get("content", ""))
                rel_file = str(body.get("file", "main.tex"))
                _ensure_workspace()
                ws_dir = get_workspace_dir()
                try:
                    target = _safe_workspace_file(ws_dir, rel_file)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                self._send_json({"ok": True, "file": rel_file, "bytes": len(content.encode("utf-8"))})
                return

            if path == "/api/wrap-tex":
                body = self._read_json()
                wrapped = wrap_plain_text_to_tex(
                    str(body.get("content", "")),
                    title=str(body.get("title", "Untitled Paper")),
                    author=str(body.get("author", "")),
                    affiliation=str(body.get("affiliation", "")),
                    abstract=str(body.get("abstract", "")),
                    style=str(body.get("style", "hmst-zh")),
                )
                self._send_json({"ok": True, "content": wrapped})
                return

            if path == "/api/build":
                body = self._read_json()
                content = str(body.get("content", ""))
                engine = str(body.get("engine", "lualatex"))
                rel_file = str(body.get("file", "main.tex"))
                is_scratch = bool(body.get("scratch", False))
                fast_mode = bool(body.get("fast", False))
                chapter_only = bool(body.get("chapterOnly", False))
                use_font_cache = bool(body.get("fontCache", True))
                try:
                    used_chapter_only = False
                    if is_scratch:
                        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
                        ws_dir = SCRATCH_DIR
                        compile_tex = SCRATCH_DIR / "main.tex"
                        old_pdf = SCRATCH_DIR / "main.pdf"
                        if old_pdf.is_file():
                            old_pdf.unlink()
                        compile_tex.write_text(content, encoding="utf-8")
                    else:
                        main_tex = _ensure_workspace()
                        ws_dir = get_workspace_dir()
                        target = _safe_workspace_file(ws_dir, rel_file)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(content, encoding="utf-8")
                        norm_rel = target.relative_to(ws_dir.resolve()).as_posix()
                        if chapter_only and norm_rel != "main.tex" and main_tex.is_file():
                            compile_tex = prepare_chapter_preview_tex(main_tex, norm_rel)
                            used_chapter_only = True
                            fast_mode = True
                        else:
                            compile_tex = main_tex
                    res = build_tex(
                        compile_tex,
                        engine=engine,
                        output_dir=ws_dir,
                        use_latexmk=not fast_mode,
                        synctex=True,
                        fast=fast_mode,
                        use_font_cache=use_font_cache,
                        chapter_only=used_chapter_only,
                    )
                    log_tail = ""
                    if res.log_path and res.log_path.is_file():
                        log_text = res.log_path.read_text(encoding="utf-8", errors="replace")
                        log_tail = "\n".join(log_text.splitlines()[-120:])
                    hints = [] if (res.returncode == 0 and res.pdf_path is not None) else diagnose_build_log(log_tail)
                    self._send_json(
                        {
                            "ok": res.returncode == 0 and res.pdf_path is not None,
                            "returncode": res.returncode,
                            "missingCharacters": res.missing_characters,
                            "durationMs": res.duration_ms,
                            "fast": fast_mode,
                            "chapterOnly": used_chapter_only,
                            "fontCacheUsed": res.font_cache_used,
                            "hasSyncTex": res.synctex_path is not None,
                            "preview": "chapter" if used_chapter_only else "full",
                            "log": log_tail,
                            "hints": hints,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "log": str(exc), "hints": []}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return

            if path == "/api/synctex/forward":
                body = self._read_json()
                is_scratch = bool(body.get("scratch", False))
                preview = str(body.get("preview", "full"))
                rel_file = str(body.get("file", "main.tex"))
                line = int(body.get("line", 1))
                end_line_raw = body.get("endLine")
                end_line = int(end_line_raw) if end_line_raw is not None else None
                col = int(body.get("col", 1))
                ws_dir = SCRATCH_DIR if is_scratch else get_workspace_dir()
                pdf_name = f"{CHAPTER_PREVIEW_STEM}.pdf" if (preview == "chapter" and not is_scratch) else "main.pdf"
                pdf_path = ws_dir / pdf_name
                try:
                    tex_path = (SCRATCH_DIR / "main.tex") if is_scratch else _safe_workspace_file(ws_dir, rel_file)
                except ValueError as exc:
                    self._send_json({"ok": False, "reason": str(exc), "boxes": []}, HTTPStatus.BAD_REQUEST)
                    return
                res = synctex_forward(tex_path, line, pdf_path, col=col, end_line=end_line)
                self._send_json(res)
                return

            if path == "/api/synctex/inverse":
                body = self._read_json()
                is_scratch = bool(body.get("scratch", False))
                preview = str(body.get("preview", "full"))
                page = int(body.get("page", 1))
                x = float(body.get("x", 0.0))
                y = float(body.get("y", 0.0))
                ws_dir = SCRATCH_DIR if is_scratch else get_workspace_dir()
                pdf_name = f"{CHAPTER_PREVIEW_STEM}.pdf" if (preview == "chapter" and not is_scratch) else "main.pdf"
                pdf_path = ws_dir / pdf_name
                res = synctex_inverse(pdf_path, page, x, y, ws_dir)
                self._send_json(res)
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
    # Warm system font cache asynchronously so the very first PDF build is fast
    threading.Thread(target=get_cached_font_slots, daemon=True).start()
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
