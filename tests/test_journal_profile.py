# Copyright (c) 2026 Jinray Xie
# Contact: xiejinhui22@mails.ucas.ac.cn
# Source-available for non-commercial use only; commercial use requires written authorization.

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from draftpaper_cli.journal_profile import resolve_journal_template
from draftpaper_cli.command_registry import command_spec
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.write_set_guard import WriteSetGuard


AAS_TEMPLATE_HTML = """
<html><body>
<h1>AASTeX Template for submissions to AAS Journals</h1>
<p>For ApJ, AJ, ApJS, ApJL, PSJ, and RNAAS. Manuscripts should use linenumbers.</p>
<pre>
%% Beginning of file 'sample701.tex'
\\documentclass[linenumbers,trackchanges]{aastex701}
\\submitjournal{ApJS}
\\begin{document}
\\title{Sample}
\\begin{abstract}
Abstract text.
\\end{abstract}
\\keywords{High energy astrophysics}
\\end{document}
</pre>
</body></html>
"""

ELSARTICLE_TEMPLATE_HTML = r"""<html><pre>
\documentclass[preprint,12pt,authoryear]{elsarticle}
\begin{document}
\begin{frontmatter}\title{Example}\end{frontmatter}
\bibliographystyle{elsarticle-harv}
\end{document}
</pre></html>"""


class JournalProfileTests(unittest.TestCase):
    def test_elsevier_template_keeps_resolved_class_frontmatter_and_style(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(root=tmp, idea="Potato plot score prediction", field="agriculture machine learning",
                                     target_journal="Computers and Electronics in Agriculture")
            html = Path(tmp)/"elsevier.html"
            html.write_text(ELSARTICLE_TEMPLATE_HTML, encoding="utf-8")
            result = resolve_journal_template(project.path, from_html=html)
            template = Path(result["latex_template"]).read_text(encoding="utf-8")
            self.assertEqual(result["documentclass"], "elsarticle")
            self.assertIn(r"\documentclass[preprint,12pt,authoryear]{elsarticle}", template)
            self.assertIn(r"\begin{frontmatter}", template)
            self.assertIn(r"\journal{Computers and Electronics in Agriculture}", template)
            self.assertIn(r"\bibliographystyle{elsarticle-harv}", template)
            self.assertIn("%%DRAFTPAPER_SECTIONS%%", template)
            self.assertNotIn(r"\documentclass[11pt]{article}", template)

    def test_journal_template_command_allows_only_derived_reference_registry_writes(self) -> None:
        spec = command_spec("resolve-journal-template")
        self.assertIsNotNone(spec)
        self.assertIn("references/bibliography_contract.json", spec.allowed_write_globs)
        self.assertIn("references/reference_duplicate_report.json", spec.allowed_write_globs)
        self.assertIn("references/reference_registry.json", spec.allowed_write_globs)
        self.assertIn("references/supplemental_bibliography_merge_report.json", spec.allowed_write_globs)
        self.assertNotIn("references/**", spec.allowed_write_globs)

    def test_journal_template_declares_its_nested_reference_transaction_receipts(self) -> None:
        spec = command_spec("resolve-journal-template")
        for path in (".draftpaper/literature_transaction.json", "references/literature_commit.json",
                     "references/literature_output_manifest.json"):
            self.assertIn(path, spec.allowed_write_globs)
        self.assertNotIn("references/**", spec.allowed_write_globs)
        self.assertNotIn("**/*", spec.allowed_write_globs)

    def test_journal_template_with_library_stays_inside_its_write_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(root=tmp, idea="UAV potato score prediction", field="agriculture machine learning",
                                     target_journal="Computers and Electronics in Agriculture")
            html = Path(tmp)/"template.html"
            html.write_text(AAS_TEMPLATE_HTML, encoding="utf-8")
            (project.path/"references/library.bib").write_text(
                '@article{sample2021,title={A potato imaging study},author={Smith, Alice},'
                'year={2021},journal={Computers and Electronics in Agriculture},'
                'doi={10.1234/test}}', encoding="utf-8")
            guard = WriteSetGuard(project.path, command_spec("resolve-journal-template"))
            with guard.observe_managed_writes():
                resolve_journal_template(project.path, from_html=html)
            report = guard.assess()
            self.assertEqual(report["violations"], [])
            for path in ("journal_profile/journal_guidelines.md", "journal_profile/template_main.tex",
                         "journal_profile/template_source.html", "latex/template/main.tex"):
                self.assertIn(path, report["attributed_write_set"])

    def test_template_text_outputs_are_owned_for_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(root=tmp, idea="Template ownership", field="agriculture", target_journal="CEA")
            html = Path(tmp)/"template.html"
            html.write_text(AAS_TEMPLATE_HTML, encoding="utf-8")
            guard = WriteSetGuard(project.path, command_spec("resolve-journal-template"))
            with guard.observe_managed_writes():
                resolve_journal_template(project.path, from_html=html)
            report = guard.assess()
            self.assertNotIn("journal_profile/template_source.html", report["unattributed_changes"])
            self.assertNotIn("latex/template/main.tex", report["unattributed_changes"])

    def test_research_preflight_command_owns_research_plan_outputs(self) -> None:
        spec = command_spec("preflight-research-feasibility")
        self.assertIsNotNone(spec)
        self.assertIn("research_plan/**", spec.allowed_write_globs)

    def test_project_capability_audit_owns_research_plan_reports(self) -> None:
        spec = command_spec("audit-project-capabilities")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.formal_stage, "capabilities")
        self.assertIn("research_plan/**", spec.allowed_write_globs)

    def test_resolve_journal_template_writes_profile_and_latex_template(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(root=tmp, idea="APJS template test", field="astronomy", target_journal="APJS")
            html = Path(tmp) / "aas.html"
            html.write_text(AAS_TEMPLATE_HTML, encoding="utf-8")

            result = resolve_journal_template(project.path, target_journal="APJS", from_html=html)

            self.assertEqual(result["status"], "written")
            self.assertEqual(result["documentclass"], "aastex701")
            profile = json.loads((project.path / "journal_profile" / "journal_profile.json").read_text(encoding="utf-8"))
            self.assertEqual(profile["target_journal"], "APJS")
            self.assertTrue(profile["rules"]["requires_linenumbers"])
            template = (project.path / "latex" / "template" / "main.tex").read_text(encoding="utf-8")
            self.assertIn(r"\documentclass[linenumbers,trackchanges]{aastex701}", template)
            self.assertIn(r"\usepackage{amsmath,amssymb}", template)
            self.assertIn("%%DRAFTPAPER_SECTIONS%%", template)

            manifest = json.loads((project.path / "journal_profile" / "stage_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "draft")
            self.assertIn("journal_profile/journal_profile.json", manifest["output_files"])

    def test_cli_resolve_journal_template_accepts_local_html_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(root=tmp, idea="CLI APJS template", field="astronomy", target_journal="APJS")
            html = Path(tmp) / "aas.html"
            html.write_text(AAS_TEMPLATE_HTML, encoding="utf-8")

            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "draftpaper_cli.cli",
                    "resolve-journal-template",
                    "--project",
                    str(project.path),
                    "--target-journal",
                    "APJS",
                    "--from-html",
                    str(html),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

            payload = json.loads(completed.stdout)
            self.assertEqual(payload["status"], "written")
            self.assertEqual(payload["documentclass"], "aastex701")
            self.assertTrue(Path(payload["latex_template"]).exists())

    def test_full_apjs_name_maps_to_aastex_and_topic_specific_keywords(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = create_project(
                root=tmp,
                idea="Self-supervised representations of survey galaxy morphology",
                field="astronomy machine learning",
                target_journal="The Astrophysical Journal Supplement Series",
            )
            html = Path(tmp) / "empty.html"
            html.write_text("<html><body>AAS journal guidance</body></html>", encoding="utf-8")
            result = resolve_journal_template(
                project.path,
                target_journal="The Astrophysical Journal Supplement Series",
                from_html=html,
            )
            self.assertEqual(result["documentclass"], "aastex701")
            template = (project.path / "latex" / "template" / "main.tex").read_text(encoding="utf-8")
            self.assertIn(r"\submitjournal{ApJS}", template)
            self.assertIn("Galaxy classification systems", template)
            self.assertNotIn("High energy astrophysics", template)


if __name__ == "__main__":
    unittest.main()
