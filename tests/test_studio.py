"""Tests for LipiTeX Studio helpers and HTTP API."""

import json
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from lipitex.studio import (
    compute_code_mtime_ms,
    create_handler,
    create_new_paper_workspace,
    diagnose_build_log,
    sync_workspace_git,
    wrap_plain_text_to_tex,
)


class TestStudioServer(unittest.TestCase):
    def test_health_check_and_translit_endpoints(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(0, 123456, "abc1234"))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["app"], "lipitex")
            self.assertEqual(data["startedCommit"], "abc1234")

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/translit",
                data=json.dumps({"scheme": "wylie", "text": "bod skad du /"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                tdata = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(tdata["result"], "བོད་སྐད་དུ།")

            # Verify HMST lint & autofix Studio endpoints
            sample_tex = "\\documentclass{article}\n\\begin{document}\nSee ‘grel by kLong-chen-pa.\n\\end{document}\n"
            lint_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/lint",
                data=json.dumps({"content": sample_tex, "profile": "hmst-en"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(lint_req, timeout=3) as resp:
                ldata = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(ldata["summary"]["errors"], 2)

            fix_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/lint/fix",
                data=json.dumps({"content": sample_tex, "profile": "hmst-en"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(fix_req, timeout=3) as resp:
                fdata = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(fdata["fixes"], 2)
            self.assertIn("’grel", fdata["content"])
            self.assertIn("Klong-chen-pa", fdata["content"])

            # Verify Studio UI HTML, Tibetan font routing, Lexicon API, and Markdown Report API
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn("格式校對", html)
            self.assertIn("寫作與排版", html)
            self.assertIn("規範條目庫", html)
            self.assertIn("格式刷", html)
            self.assertIn("formatPainterBtn", html)
            self.assertIn("LipiTibetan", html)
            self.assertIn("U+0F00-0FFF", html)

            # Verify novice plain-text-to-LaTeX wrapper endpoint
            wrap_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/wrap-tex",
                data=json.dumps({
                    "title": "藏文與西夏文測試",
                    "author": "測試作者",
                    "content": "# 導言\n\n藏文 བོད་སྐད་དུ། 與西夏文 𗴂𗹭 100% & 正常。",
                    "style": "hmst-zh",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(wrap_req, timeout=3) as resp:
                wdata = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(wdata["ok"])
            self.assertIn("\\documentclass", wdata["content"])
            self.assertIn("\\section{導言}", wdata["content"])
            self.assertIn("\\tib{བོད་སྐད་དུ།}", wdata["content"])
            self.assertIn("\\tangut{𗴂𗹭}", wdata["content"])
            self.assertIn("100\\% \\&", wdata["content"])

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/lexicon", timeout=3) as resp:
                lex = json.loads(resp.read().decode("utf-8"))
            self.assertGreaterEqual(len(lex.get("entries", [])), 50)

            rep_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/lint/report",
                data=json.dumps({"content": sample_tex, "profile": "hmst-en"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(rep_req, timeout=3) as resp:
                rdata = json.loads(resp.read().decode("utf-8"))
            self.assertIn("HMST Philological Style Audit", rdata["markdown"])

            self.assertGreater(compute_code_mtime_ms(), 0)
        finally:
            server.shutdown()
            server.server_close()


    def test_novice_helpers(self) -> None:
        wrapped = wrap_plain_text_to_tex(
            "## 小節\n\n梵文 प्रज्ञा 與藏文 ཤེས་རབ།。",
            title="Test",
            style="hmst-en",
        )
        self.assertIn("\\subsection{小節}", wrapped)
        self.assertIn("\\skt{प्रज्ञा}", wrapped)
        self.assertIn("\\tib{ཤེས་རབ།}", wrapped)

        uhh = wrap_plain_text_to_tex(
            "# Introduction\n\nTibetan བོད་སྐད་དུ། study.",
            title="UHH Master Thesis Specimen",
            author="Sample Student",
            affiliation="Abteilung für Kultur und Geschichte Indiens und Tibets",
            style="uhh-ma",
        )
        self.assertIn("\\documentclass[", uhh)
        self.assertIn("scrreprt", uhh)
        self.assertIn("\\newcommand{\\uhhThesisTitle}{UHH Master Thesis Specimen}", uhh)
        self.assertIn("\\newcommand{\\uhhAuthor}{Sample Student}", uhh)
        self.assertIn("Eidesstattliche Versicherung", uhh)
        self.assertIn("\\tib{བོད་སྐད་དུ།}", uhh)

        hints = diagnose_build_log("! Misplaced alignment tab character &.\nl.12 Foo & Bar\n")
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0]["line"], 12)
        self.assertIn("&", hints[0]["summary"])

    def test_multifile_workspace_listing(self) -> None:
        import os
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sections").mkdir()
            (root / "main.tex").write_text(
                "\\documentclass{article}\n\\begin{document}\n\\input{sections/01_intro}\n\\end{document}\n",
                encoding="utf-8",
            )
            (root / "sections" / "01_intro.tex").write_text(
                "\\section{Introduction}\nHello world.\n",
                encoding="utf-8",
            )
            old_env = os.environ.get("LIPITEX_WORKSPACE")
            os.environ["LIPITEX_WORKSPACE"] = str(root)
            server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(0, 123456, "abc1234"))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/files", timeout=3) as resp:
                    meta = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(meta["defaultFile"], "sections/01_intro.tex")
                paths = [f["path"] for f in meta["files"]]
                self.assertEqual(paths, ["main.tex", "sections/01_intro.tex"])
                groups = {f["path"]: f["group"] for f in meta["files"]}
                self.assertEqual(groups["main.tex"], "config")
                self.assertEqual(groups["sections/01_intro.tex"], "body")

                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/workspaces", timeout=3) as resp:
                    ws_data = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(any(w["path"] == str(root.resolve()) for w in ws_data["workspaces"]))

                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/document?file=sections/01_intro.tex", timeout=3
                ) as resp:
                    doc = json.loads(resp.read().decode("utf-8"))
                self.assertIn("Introduction", doc["content"])
            finally:
                server.shutdown()
                server.server_close()
                if old_env is None:
                    os.environ.pop("LIPITEX_WORKSPACE", None)
                else:
                    os.environ["LIPITEX_WORKSPACE"] = old_env

    def test_workspace_git_cloud_sync(self) -> None:
        import subprocess
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            remote = base / "remote.git"
            repo = base / "papers"
            paper_dir = repo / "paper1"
            paper_dir.mkdir(parents=True)

            subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
            subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo), check=True)
            subprocess.run(["git", "remote", "add", "origin", str(remote)], cwd=str(repo), check=True)
            (paper_dir / "main.tex").write_text("Initial\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)
            subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(repo), check=True, capture_output=True)

            (paper_dir / "main.tex").write_text("Updated chapter\n", encoding="utf-8")
            res = sync_workspace_git(paper_dir, mode="both", filename="main.tex")
            self.assertTrue(res["ok"])
            self.assertTrue(res["committed"])
            self.assertTrue(res["pushed"])

            # Verify bare remote received the commit
            log = subprocess.run(
                ["git", "--git-dir", str(remote), "log", "main", "--oneline", "-n", "1"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            self.assertIn("docs(lipitex): save main.tex", log)

    def test_new_paper_workspace_isolation(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest import mock

        import lipitex.studio as studio_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "studio_config.json"
            old_ws = root / "old_thesis"
            old_ws.mkdir()
            (old_ws / "main.tex").write_text("% ORIGINAL THESIS\n", encoding="utf-8")
            (old_ws / "main.pdf").write_bytes(b"%PDF-1.4 old")

            with mock.patch.object(studio_mod, "STUDIO_CONFIG_PATH", cfg_path):
                studio_mod.set_active_workspace(str(old_ws))
                new_dir = create_new_paper_workspace(
                    "New Philology Paper",
                    "\\documentclass{lipitex-article}\n\\begin{document}\nHello.\n\\end{document}\n",
                    style="hmst-zh",
                    base_dir=root / "papers",
                )
                self.assertTrue(new_dir.is_dir())
                self.assertNotEqual(new_dir.resolve(), old_ws.resolve())
                self.assertTrue((new_dir / "main.tex").is_file())
                self.assertFalse((new_dir / "main.pdf").exists())
                meta = studio_mod.list_workspace_tex_files(new_dir)
                self.assertEqual(len(meta["files"]), 1)
                self.assertFalse(meta["hasPdf"])
                self.assertEqual(meta["defaultProfile"], "hmst-zh")
                # Ensure old workspace remains completely untouched
                self.assertEqual((old_ws / "main.tex").read_text(encoding="utf-8"), "% ORIGINAL THESIS\n")
                self.assertTrue((old_ws / "main.pdf").is_file())

                # Creating a second paper with the same title gets a unique suffix
                new_dir_2 = create_new_paper_workspace(
                    "New Philology Paper",
                    "\\documentclass{lipitex-article}\n\\begin{document}\nSecond.\n\\end{document}\n",
                    style="hmst-en",
                    base_dir=root / "papers",
                )
                self.assertNotEqual(new_dir_2.resolve(), new_dir.resolve())
                self.assertTrue(new_dir_2.name.endswith("-2"))

                # Custom folder_name overrides title slug
                new_dir_3 = create_new_paper_workspace(
                    "Master Research Proposal",
                    "\\documentclass{lipitex-article}\n\\begin{document}\nProposal.\n\\end{document}\n",
                    style="hmst-zh",
                    folder_name="ma-research-proposal",
                    base_dir=root / "papers",
                )
                self.assertEqual(new_dir_3.name, "ma-research-proposal")

    def test_synctex_parser_and_vendor_pdfjs_endpoints(self) -> None:
        from lipitex.builder import _parse_synctex_view_output

        sample_stdout = (
            "This is SyncTeX command line utility, version 1.5\n"
            "SyncTeX result begin\n"
            "Output:main.pdf\n"
            "Page:2\n"
            "x:82.5\n"
            "y:410.0\n"
            "h:72.0\n"
            "v:412.5\n"
            "W:440.0\n"
            "H:11.2\n"
            "SyncTeX result end\n"
        )
        boxes = _parse_synctex_view_output(sample_stdout)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(boxes[0]["page"], 2)
        self.assertAlmostEqual(boxes[0]["h"], 72.0)
        self.assertAlmostEqual(boxes[0]["v"], 412.5)
        self.assertAlmostEqual(boxes[0]["w"], 440.0)
        self.assertAlmostEqual(boxes[0]["height"], 11.2)

        server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(0, 123456, "abc1234"))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/pdfjs/pdf.min.mjs", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))
                self.assertGreater(len(resp.read()), 50000)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/cm6/cm6.bundle.min.js", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))
                self.assertGreater(len(resp.read()), 100000)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as resp:
                html = resp.read().decode("utf-8")
            self.assertIn("/vendor/pdfjs/pdf.min.mjs", html)
            self.assertIn("/vendor/cm6/cm6.bundle.min.js", html)
            self.assertIn("syncFollowChk", html)
            self.assertIn("autoCompileChk", html)
            self.assertIn("buildModeSelect", html)
            self.assertIn("chapterOnlyChk", html)
            self.assertIn("pdfSearchInput", html)
        finally:
            server.shutdown()
            server.server_close()

    def test_chapter_preview_symbols_and_font_cache_cfg(self) -> None:
        import tempfile
        from pathlib import Path
        from lipitex.builder import _build_font_cache_cfg, prepare_chapter_preview_tex
        from lipitex.studio import extract_workspace_symbols

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sections").mkdir()
            main_tex = root / "main.tex"
            main_tex.write_text(
                "\\documentclass{lipitex-article}\n"
                "\\newcommand{\\mycustom}[1]{#1}\n"
                "\\begin{document}\n"
                "\\tableofcontents\n"
                "\\input{sections/01_intro}\n"
                "\\input{sections/02_body}\n"
                "\\end{document}\n",
                encoding="utf-8",
            )
            (root / "sections" / "01_intro.tex").write_text(
                "\\section{Intro}\\label{sec:intro}\nTibetan \\tib{བོད་སྐད་དུ།}.\n",
                encoding="utf-8",
            )
            (root / "sections" / "02_body.tex").write_text(
                "\\section{Body}\\label{sec:body}\nSee Section~\\ref{sec:intro}.\n",
                encoding="utf-8",
            )
            (root / "refs.bib").write_text(
                "@book{almogi2009,\n  author = {Orna Almogi},\n  year = {2009}\n}\n",
                encoding="utf-8",
            )

            preview = prepare_chapter_preview_tex(main_tex, "sections/02_body.tex")
            ptext = preview.read_text(encoding="utf-8")
            self.assertIn("\\input{sections/02_body}", ptext)
            self.assertNotIn("\\input{sections/01_intro}", ptext)
            self.assertNotIn("\\tableofcontents", ptext)
            # Original main.tex untouched
            self.assertIn("\\input{sections/01_intro}", main_tex.read_text(encoding="utf-8"))

            syms = extract_workspace_symbols(root)
            label_names = {x["name"] for x in syms["labels"]}
            cite_keys = {x["key"] for x in syms["citations"]}
            self.assertEqual(label_names, {"sec:intro", "sec:body"})
            self.assertIn("almogi2009", cite_keys)
            self.assertIn("\\mycustom", syms["macros"])

            # Chapter 02 only has Latin -> font cache prunes unused CJK/Tibetan/Tangut/Devanagari
            cfg = _build_font_cache_cfg(preview, prune_unused=True)
            if cfg is not None:
                self.assertIn("\\def\\lipitex@skip@tibetan{1}", cfg)
                self.assertIn("\\def\\lipitex@skip@luatexja{1}", cfg)

    def test_markdown_obsidian_vault_endpoints(self) -> None:
        import os
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            vault = Path(tmp)
            (vault / ".obsidian" / "snippets").mkdir(parents=True)
            (vault / ".obsidian" / "appearance.json").write_text(
                json.dumps(
                    {
                        "textFontFamily": "Times New Roman,Tangut N4694,SimSong",
                        "monospaceFontFamily": "PT Mono,Tangut N4694,SimSong",
                        "enabledCssSnippets": ["normal-tangut"],
                    }
                ),
                encoding="utf-8",
            )
            (vault / ".obsidian" / "community-plugins.json").write_text(
                json.dumps(["ling-gloss", "obsidian-git"]),
                encoding="utf-8",
            )
            (vault / ".obsidian" / "snippets" / "normal-tangut.css").write_text(
                ".ling-gloss-level-a { font-style:normal; }\n",
                encoding="utf-8",
            )
            (vault / "Tibetan").mkdir()
            (vault / "Index.md").write_text("---\ntags: [philology]\n---\n# Index\nSee [[Notes]] #tangut.\n", encoding="utf-8")
            (vault / "Tibetan" / "Notes.md").write_text("# Notes\nབོད་སྐད་དུ། See [[Index]].\n", encoding="utf-8")
            (vault / "Tibetan" / "sample.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            old_env = os.environ.get("LIPITEX_MD_VAULT")
            os.environ["LIPITEX_MD_VAULT"] = str(vault)
            server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(0, 123456, "abc1234"))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/md/files", timeout=3) as resp:
                    meta = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(meta["isObsidian"])
                paths = {f["path"] for f in meta["files"]}
                self.assertEqual(paths, {"Index.md", "Tibetan/Notes.md"})

                # Verify dynamic .obsidian/ appearance, plugins & CSS snippet loading
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/md/obsidian-config", timeout=3) as resp:
                    ob_cfg = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ob_cfg["isObsidian"])
                self.assertIn("Times New Roman", ob_cfg["appearance"]["textFontFamily"])
                self.assertEqual(ob_cfg["communityPlugins"], ["ling-gloss", "obsidian-git"])
                self.assertEqual(ob_cfg["snippets"], ["normal-tangut"])
                self.assertIn("font-style:normal", ob_cfg["snippetsCss"])

                # Verify full-vault global search
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/md/search?q=Notes", timeout=3) as resp:
                    sdata = json.loads(resp.read().decode("utf-8"))
                self.assertGreaterEqual(sdata["totalMatches"], 1)
                self.assertTrue(any(r["file"] == "Index.md" for r in sdata["results"]))

                # Verify backlinks, outgoing links & vault-wide tags
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/md/links?file=Tibetan/Notes.md", timeout=3
                ) as resp:
                    ldata = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(any(b["file"] == "Index.md" for b in ldata["backlinks"]))
                self.assertIn("Index", ldata["outgoing"])
                tag_names = {t["tag"] for t in ldata["tags"]}
                self.assertIn("philology", tag_names)
                self.assertIn("tangut", tag_names)

                # Verify Daily Note endpoint
                daily_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/md/daily",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(daily_req, timeout=3) as resp:
                    daily = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(daily["ok"])
                self.assertTrue(daily["file"].endswith(".md"))
                self.assertTrue((vault / daily["file"]).is_file())

                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/md/note?file=Tibetan/Notes.md", timeout=3
                ) as resp:
                    note = json.loads(resp.read().decode("utf-8"))
                self.assertIn("བོད་སྐད་དུ།", note["content"])

                # Create a new note via POST /api/md/note
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/md/note",
                    data=json.dumps({"file": "NewNote", "content": "# New\nHello!\n", "create": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    created = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(created["ok"])
                self.assertEqual(created["file"], "NewNote.md")
                self.assertTrue((vault / "NewNote.md").is_file())

                # Resolve short Obsidian asset name via /api/md/asset
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/md/asset?ref=sample.png", timeout=3
                ) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/png")

                # Create a new empty folder via POST /api/md/folder
                f_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/md/folder",
                    data=json.dumps({"path": "Archive/2026"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(f_req, timeout=3) as resp:
                    fdata = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(fdata["ok"])
                self.assertIn("Archive/2026", fdata["meta"]["folders"])

                # Rename note & verify automatic [[wikilink]] update in Index.md
                ren_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/md/rename",
                    data=json.dumps(
                        {"oldPath": "Tibetan/Notes.md", "newPath": "Archive/2026/TibNotes.md", "isFolder": False}
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(ren_req, timeout=3) as resp:
                    rdata = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(rdata["ok"])
                self.assertEqual(rdata["newPath"], "Archive/2026/TibNotes.md")
                self.assertGreaterEqual(rdata["updatedLinks"], 1)
                self.assertIn("[[TibNotes]]", (vault / "Index.md").read_text(encoding="utf-8"))
                self.assertTrue((vault / "Archive" / "2026" / "TibNotes.md").is_file())

                # Safe delete (moves into .trash/)
                del_req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/md/delete",
                    data=json.dumps({"path": "NewNote.md", "isFolder": False}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(del_req, timeout=3) as resp:
                    ddata = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(ddata["ok"])
                self.assertFalse((vault / "NewNote.md").exists())
                self.assertTrue((vault / ".trash" / "NewNote.md").is_file())
            finally:
                server.shutdown()
                server.server_close()
                if old_env is None:
                    os.environ.pop("LIPITEX_MD_VAULT", None)
                else:
                    os.environ["LIPITEX_MD_VAULT"] = old_env


if __name__ == "__main__":
    unittest.main()
