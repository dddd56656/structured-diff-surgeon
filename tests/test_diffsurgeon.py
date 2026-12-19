"""Comprehensive unittest + pytest-compatible tests for structured-diff-surgeon."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from diffsurgeon.cleaners import CleanConfig, clean_document
from diffsurgeon.cli import main
from diffsurgeon.json_diff import diff_json
from diffsurgeon.md_diff import diff_markdown, parse_markdown_sections
from diffsurgeon.reporter import (
    render_clean_html,
    render_clean_markdown,
    render_combined_html,
    render_json_diff_html,
    render_md_diff_html,
    render_sql_diff_html,
)
from diffsurgeon.sql_diff import diff_sql_ddl, parse_sql_schema, tokenize_sql


class TestCleaners(unittest.TestCase):
    def test_strips_running_headers_footers_pages_timestamps_ansi_and_hyphens(self) -> None:
        noisy = (
            "\x1b[31mQuarterly Spec — v1.0\x1b[0m\n"
            "Generated on: 2026-03-01 08:00:00 UTC\n"
            "CONFIDENTIAL — DO NOT DISTRIBUTE\n"
            "\n"
            "# Section A\n"
            "The architec-\n"
            "ture processes multi-page documents.\n"
            "\n\n\n"
            "Page 1 of 3\n"
            "Acme Footer · Internal\n"
            "\f"
            "Quarterly Spec — v1.0\n"
            "Generated on: 2026-03-01 08:00:01 UTC\n"
            "CONFIDENTIAL — DO NOT DISTRIBUTE\n"
            "\n"
            "# Section B\n"
            "Body content with preserved code:\n"
            "```python\n"
            "x = 'keep-\n"
            "me'\n"
            "```\n"
            "Page 2 of 3\n"
            "Acme Footer · Internal\n"
            "\f"
            "Quarterly Spec — v1.0\n"
            "Generated on: 2026-03-01 08:00:02 UTC\n"
            "CONFIDENTIAL — DO NOT DISTRIBUTE\n"
            "\n"
            "# Section C\n"
            "Final paragraph stays intact.\n"
            "第 3 页 / 共 3 页\n"
            "Acme Footer · Internal\n"
        )
        rep = clean_document(noisy)
        self.assertNotIn("\x1b[31m", rep.cleaned_text)
        self.assertNotIn("Quarterly Spec", rep.cleaned_text)
        self.assertNotIn("Acme Footer", rep.cleaned_text)
        self.assertNotIn("Page 1 of 3", rep.cleaned_text)
        self.assertNotIn("第 3 页", rep.cleaned_text)
        self.assertNotIn("CONFIDENTIAL", rep.cleaned_text)
        self.assertNotIn("Generated on:", rep.cleaned_text)
        self.assertIn("architecture processes multi-page documents.", rep.cleaned_text)
        self.assertIn("Final paragraph stays intact.", rep.cleaned_text)
        # Code fence content must NOT be hyphen-joined.
        self.assertIn("x = 'keep-\nme'", rep.cleaned_text)
        self.assertGreater(rep.lines_removed, 15)
        self.assertGreater(rep.compression_ratio, 0.35)
        self.assertGreaterEqual(rep.ansi_codes_removed, 2)
        self.assertEqual(rep.hyphenations_fixed, 1)
        self.assertEqual(rep.form_feeds_removed, 2)
        self.assertGreaterEqual(rep.removed_breakdown["running_header"], 3)
        self.assertGreaterEqual(rep.removed_breakdown["running_footer"], 3)
        self.assertEqual(rep.removed_breakdown["page_number"], 3)
        self.assertEqual(rep.removed_breakdown["timestamp"], 3)
        self.assertEqual(rep.removed_breakdown["boilerplate"], 3)

    def test_preserves_meaningful_prose_and_headings_without_form_feeds(self) -> None:
        text = (
            "# Overview\n"
            "We validate every contract before release.\n"
            "We validate every contract before release.\n"
            "We validate every contract before release.\n"
            "\n"
            "## Details\n"
            "Normal sentence with date 2026-12-01 stays untouched.\n"
        )
        rep = clean_document(text)
        self.assertIn("# Overview", rep.cleaned_text)
        self.assertIn("## Details", rep.cleaned_text)
        self.assertIn("2026-12-01 stays untouched.", rep.cleaned_text)
        self.assertEqual(rep.cleaned_text.count("We validate every contract before release."), 3)

    def test_inline_timestamp_normalization_opt_in(self) -> None:
        text = "Job finished at 2026-04-10T12:34:56Z with status ok.\n"
        default_rep = clean_document(text)
        self.assertIn("2026-04-10T12:34:56Z", default_rep.cleaned_text)
        norm_rep = clean_document(text, CleanConfig(normalize_inline_timestamps=True))
        self.assertIn("<TIMESTAMP>", norm_rep.cleaned_text)
        self.assertEqual(norm_rep.inline_timestamps_normalized, 1)

    def test_no_ff_boilerplate_detection_strips_spaced_watermarks(self) -> None:
        chunks = [
            "Acme Report | Confidential | 2026\n"
            f"# Chapter {i}\n"
            f"Unique technical findings for chapter {i} covering latency, throughput, and memory.\n"
            for i in range(1, 5)
        ]
        doc = "\n\n".join(chunks)
        rep = clean_document(doc)
        self.assertNotIn("Acme Report | Confidential", rep.cleaned_text)
        self.assertEqual(rep.removed_breakdown["boilerplate"], 4)
        for i in range(1, 5):
            self.assertIn(f"# Chapter {i}", rep.cleaned_text)


class TestMarkdownDiff(unittest.TestCase):
    def test_ignores_headings_inside_code_fences(self) -> None:
        md = (
            "# Real Heading\n"
            "```bash\n"
            "# Not a heading!\n"
            "echo hello\n"
            "```\n"
            "## Second Heading\n"
            "Body.\n"
        )
        sections = parse_markdown_sections(md)
        self.assertEqual([s.title for s in sections], ["Real Heading", "Second Heading"])

    def test_detects_moved_added_removed_modified_and_table_code_diffs(self) -> None:
        old_md = (
            "# Intro\n"
            "Stable intro paragraph.\n\n"
            "## Alpha\n"
            "Original alpha prose.\n\n"
            "```python\n"
            "def f(x):\n"
            "    return x + 1\n"
            "```\n\n"
            "## Pricing\n"
            "| Plan | QPS | Price |\n"
            "| --- | --- | --- |\n"
            "| Free | 10 | $0 |\n"
            "| Pro | 100 | $49 |\n\n"
            "## Security\n"
            "Zero external calls.\n\n"
            "## Deprecated\n"
            "Old adapter notes.\n"
        )
        new_md = (
            "# Intro\n"
            "Stable intro paragraph.\n\n"
            "## Security\n"
            "Zero external calls.\n\n"
            "## Alpha\n"
            "Updated alpha prose with details.\n\n"
            "```python\n"
            "def f(x, step=2):\n"
            "    return x + step\n"
            "```\n\n"
            "## Pricing\n"
            "| Plan | QPS | Price | SLA |\n"
            "| --- | --- | --- | --- |\n"
            "| Free | 15 | $0 | Best-effort |\n"
            "| Pro | 100 | $59 | 99.9% |\n"
            "| Team | 300 | $149 | 99.95% |\n\n"
            "## Observability\n"
            "Metrics exported.\n"
        )
        rep = diff_markdown(old_md, new_md)
        by_title = {s.title: s for s in rep.sections}

        self.assertEqual(by_title["Intro"].status, "UNCHANGED")
        self.assertEqual(by_title["Security"].status, "MOVED")
        self.assertTrue(by_title["Security"].is_moved)
        self.assertEqual(by_title["Alpha"].status, "MODIFIED")
        self.assertEqual(by_title["Observability"].status, "ADDED")
        self.assertEqual(by_title["Deprecated"].status, "REMOVED")

        # Code block diff must preserve opening and closing fences.
        alpha_code = by_title["Alpha"].code_diffs[0]
        self.assertEqual(alpha_code.status, "MODIFIED")
        joined_code = "\n".join(alpha_code.diff_lines)
        self.assertIn("```python", joined_code)
        self.assertIn("```", joined_code)
        self.assertIn("+    return x + step", joined_code)

        # Table cell-level diff checks.
        tbl_diff = by_title["Pricing"].table_diffs[0]
        self.assertEqual(tbl_diff.status, "MODIFIED")
        self.assertEqual(tbl_diff.added_columns, ["SLA"])
        self.assertEqual(len(tbl_diff.added_rows), 1)
        self.assertEqual(tbl_diff.added_rows[0][0], "Team")
        changes = {(c.row_key, c.column): (c.old_value, c.new_value) for c in tbl_diff.cell_changes}
        self.assertEqual(changes[("Free", "QPS")], ("10", "15"))
        self.assertEqual(changes[("Pro", "Price")], ("$49", "$59"))

    def test_pre_clean_eliminates_noise_diff(self) -> None:
        v1 = "Doc Header\nGenerated on: 2026-01-01 00:00:00\n# Title\nClean body.\nPage 1 of 2\n\fDoc Header\nGenerated on: 2026-01-01 00:00:01\n# Two\nMore.\nPage 2 of 2\n"
        v2 = "Doc Header\nGenerated on: 2026-02-02 12:34:56\n# Title\nClean body.\nPage 1 of 2\n\fDoc Header\nGenerated on: 2026-02-02 12:34:57\n# Two\nMore.\nPage 2 of 2\n"
        rep = diff_markdown(v1, v2, pre_clean=True)
        self.assertFalse(rep.has_changes)
        self.assertIsNotNone(rep.clean_old)


class TestJsonDiff(unittest.TestCase):
    def test_key_order_insensitive_and_numeric_tolerance(self) -> None:
        old = {"b": 1, "a": {"y": 10.00001, "x": True}}
        new = {"a": {"x": True, "y": 10.00002}, "b": 1}
        rep = diff_json(old, new, abs_tol=1e-4)
        self.assertEqual(rep.changes, [])
        self.assertFalse(rep.has_breaking)

    def test_bool_vs_int_is_breaking_type_change(self) -> None:
        rep = diff_json({"flag": True}, {"flag": 1})
        self.assertEqual(len(rep.changes), 1)
        self.assertEqual(rep.changes[0].severity, "BREAKING")
        self.assertIn("boolean -> integer", rep.changes[0].reason)

    def test_rfc6902_escaping_breaking_and_id_keyed_arrays(self) -> None:
        old = {
            "a/b": "keep",
            "t~k": 100,
            "removed_key": "gone",
            "version": "1.0",
            "items": [
                {"id": "u1", "role": "viewer"},
                {"id": "u2", "role": "editor"},
                {"id": "u3", "role": "guest"},
            ],
        }
        new = {
            "a/b": "keep",
            "t~k": 100,
            "version": 2,
            "added_key": {"ok": True},
            "items": [
                {"id": "u2", "role": "admin"},
                {"id": "u1", "role": "viewer"},
                {"id": "u4", "role": "member"},
            ],
        }
        rep = diff_json(old, new, id_keys=("id",))
        by_sem = {c.semantic_path: c for c in rep.changes}

        self.assertEqual(by_sem["/removed_key"].op, "remove")
        self.assertEqual(by_sem["/removed_key"].severity, "BREAKING")
        self.assertEqual(by_sem["/version"].op, "replace")
        self.assertEqual(by_sem["/version"].severity, "BREAKING")
        self.assertEqual(by_sem["/added_key"].op, "add")
        self.assertEqual(by_sem["/added_key"].severity, "NON_BREAKING")

        # ID-keyed matching must track u2 role change and u3/u4 add/remove without blaming u1!
        self.assertIn("/items[id=u2]/role", by_sem)
        self.assertEqual(by_sem["/items[id=u2]/role"].old_value, "editor")
        self.assertEqual(by_sem["/items[id=u2]/role"].new_value, "admin")
        self.assertNotIn("/items[id=u1]/role", by_sem)
        self.assertEqual(by_sem["/items[id=u3]"].op, "remove")
        self.assertEqual(by_sem["/items[id=u4]"].op, "add")
        self.assertEqual(len(rep.reordered_arrays), 1)

        # Pointer escaping check.
        esc_rep = diff_json({"a/b": 1, "m~n": 2}, {"a/b": 2, "m~n": 3})
        paths = {c.path for c in esc_rep.changes}
        self.assertEqual(paths, {"/a~1b", "/m~0n"})

        # RFC 6902 patch shape sanity.
        ops = rep.to_rfc6902()
        for op in ops:
            self.assertIn(op["op"], ("add", "remove", "replace"))
            self.assertTrue(op["path"].startswith("/"))


class TestSqlDiff(unittest.TestCase):
    def test_tokenizer_handles_comments_quotes_and_identifiers(self) -> None:
        sql = """
        -- line comment with 'quote'
        /* block comment */
        CREATE TABLE "my_tbl" (
            `id` BIGINT PRIMARY KEY,
            note VARCHAR(50) DEFAULT 'a, b''c'
        );
        """
        toks = tokenize_sql(sql)
        vals = [t.value for t in toks]
        self.assertIn("my_tbl", vals)
        self.assertIn("'a, b''c'", vals)
        self.assertNotIn("comment", vals)

    def test_parser_and_breaking_flags_and_migration_sanity(self) -> None:
        old_sql = """
        CREATE TABLE accounts (
            id BIGSERIAL PRIMARY KEY,
            email VARCHAR(255) NOT NULL UNIQUE,
            bio VARCHAR(200),
            legacy_col TEXT,
            balance NUMERIC(12, 4) DEFAULT 0,
            age BIGINT
        );
        CREATE TABLE old_audit (id INT PRIMARY KEY);
        CREATE INDEX idx_acc_email ON accounts (email);
        """
        new_sql = """
        CREATE TABLE accounts (
            id BIGSERIAL PRIMARY KEY,
            email VARCHAR(255) NOT NULL UNIQUE,
            bio VARCHAR(100) NOT NULL,
            balance NUMERIC(10, 2) DEFAULT 0,
            age INT,
            required_new VARCHAR(32) NOT NULL,
            optional_new TEXT DEFAULT 'n/a'
        );
        CREATE TABLE new_events (id BIGSERIAL PRIMARY KEY, payload JSONB);
        CREATE INDEX idx_acc_email ON accounts (email);
        CREATE INDEX idx_acc_age ON accounts (age);
        """
        parsed = parse_sql_schema(old_sql)
        self.assertIn("accounts", parsed)
        self.assertEqual(parsed["accounts"].primary_keys, ["id"])
        self.assertEqual(parsed["accounts"].columns["balance"].precision, 12)
        self.assertEqual(parsed["accounts"].columns["balance"].scale, 4)

        rep = diff_sql_ddl(old_sql, new_sql)
        self.assertTrue(rep.has_breaking)

        kinds = {(c.kind, c.table, c.column): c for c in rep.changes}
        self.assertEqual(kinds[("TABLE_DROPPED", "old_audit", None)].severity, "BREAKING")
        self.assertEqual(kinds[("TABLE_ADDED", "new_events", None)].severity, "NON_BREAKING")
        self.assertEqual(kinds[("COLUMN_DROPPED", "accounts", "legacy_col")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_NULLABILITY_CHANGED", "accounts", "bio")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_TYPE_CHANGED", "accounts", "bio")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_TYPE_CHANGED", "accounts", "balance")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_TYPE_CHANGED", "accounts", "age")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_ADDED", "accounts", "required_new")].severity, "BREAKING")
        self.assertEqual(kinds[("COLUMN_ADDED", "accounts", "optional_new")].severity, "NON_BREAKING")
        self.assertEqual(kinds[("INDEX_ADDED", "accounts", None)].severity, "NON_BREAKING")

        mig = rep.migration_script()
        self.assertIn("CREATE TABLE new_events", mig)
        self.assertIn("ALTER TABLE accounts ADD COLUMN optional_new", mig)
        self.assertIn("UPDATE accounts SET bio =", mig)
        self.assertIn("ALTER TABLE accounts ALTER COLUMN bio SET NOT NULL", mig)
        self.assertIn("[BREAKING]", mig)
        self.assertIn("-- ALTER TABLE accounts DROP COLUMN legacy_col", mig)

    def test_non_breaking_widening_and_relaxation(self) -> None:
        old_sql = "CREATE TABLE t (id INT PRIMARY KEY, name VARCHAR(50) NOT NULL);"
        new_sql = "CREATE TABLE t (id BIGINT PRIMARY KEY, name VARCHAR(255) NULL);"
        rep = diff_sql_ddl(old_sql, new_sql)
        self.assertFalse(rep.has_breaking)
        sevs = {(c.column, c.kind): c.severity for c in rep.changes}
        self.assertEqual(sevs[("id", "COLUMN_TYPE_CHANGED")], "WARNING")
        self.assertEqual(sevs[("name", "COLUMN_TYPE_CHANGED")], "WARNING")
        self.assertEqual(sevs[("name", "COLUMN_NULLABILITY_CHANGED")], "NON_BREAKING")


class TestReporterSecurityAndZeroCDN(unittest.TestCase):
    def test_zero_cdn_and_xss_escaping_across_all_html_renderers(self) -> None:
        payload = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
        clean_rep = clean_document(f"{payload}\nPage 1 of 2\n\f{payload}\nPage 2 of 2\n")
        md_rep = diff_markdown(f"# {payload}\nold {payload}", f"# {payload}\nnew {payload}\n\n## Added {payload}\ntext")
        json_rep = diff_json({payload: "<a>"}, {payload: "<b>", "extra": payload})
        sql_rep = diff_sql_ddl(
            f"CREATE TABLE t (id INT PRIMARY KEY, note VARCHAR(10) DEFAULT '{payload}');",
            "CREATE TABLE t (id INT PRIMARY KEY, note VARCHAR(20));",
        )

        pages = [
            render_clean_html(clean_rep),
            render_md_diff_html(md_rep),
            render_json_diff_html(json_rep),
            render_sql_diff_html(sql_rep),
            render_combined_html(
                clean_report=clean_rep,
                md_report=md_rep,
                json_report=json_rep,
                sql_report=sql_rep,
            ),
        ]
        # Reject any external CDN/resource URL inside src/href/@import.
        ext_re = re.compile(r'(?:src|href)\s*=\s*["\']https?://|@import\s+url\(\s*["\']?https?://', re.IGNORECASE)
        for html_doc in pages:
            self.assertIsNone(ext_re.search(html_doc))
            self.assertNotIn("<script>alert(", html_doc)
            self.assertNotIn("<img src=x onerror=alert(1)>", html_doc)
            self.assertIn("&lt;script&gt;alert(", html_doc)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_doc)
            self.assertIn("function esc(str)", html_doc)
            self.assertIn("<svg", html_doc)
            self.assertIn("collapse-toggle", html_doc)
            self.assertIn("theme-toggle", html_doc)

        self.assertIn("Document Cleanup Report", render_clean_markdown(clean_rep))


class TestCLI(unittest.TestCase):
    def test_demo_and_subcommand_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            demo_dir = tmp_path / "demo"
            self.assertEqual(main(["demo", "--out-dir", str(demo_dir)]), 0)
            self.assertTrue((demo_dir / "demo_report.html").is_file())
            self.assertTrue((demo_dir / "demo_summary.md").is_file())
            self.assertTrue((demo_dir / "migration_v1_to_v2.sql").is_file())

            html_text = (demo_dir / "demo_report.html").read_text(encoding="utf-8")
            self.assertIn("Markdown Diff", html_text)
            self.assertIn("SQL DDL Diff", html_text)
            self.assertNotRegex(html_text, r'(?:src|href)\s*=\s*["\']https?://')

            # --fail-on-breaking must exit 1 on breaking JSON diff and 0 on non-breaking.
            j_old = tmp_path / "old.json"
            j_new_brk = tmp_path / "new_brk.json"
            j_new_ok = tmp_path / "new_ok.json"
            j_old.write_text(json.dumps({"a": 1, "b": "x"}), encoding="utf-8")
            j_new_brk.write_text(json.dumps({"a": 1}), encoding="utf-8")
            j_new_ok.write_text(json.dumps({"a": 1, "b": "x", "c": True}), encoding="utf-8")
            self.assertEqual(main(["diff-json", str(j_old), str(j_new_brk), "--fail-on-breaking", "--md", str(tmp_path / "j.md")]), 1)
            self.assertEqual(main(["diff-json", str(j_old), str(j_new_ok), "--fail-on-breaking", "--md", str(tmp_path / "j2.md")]), 0)

            # --fail-on-breaking on SQL diff.
            s_old = tmp_path / "old.sql"
            s_new = tmp_path / "new.sql"
            s_old.write_text("CREATE TABLE u (id INT PRIMARY KEY, x INT);", encoding="utf-8")
            s_new.write_text("CREATE TABLE u (id INT PRIMARY KEY);", encoding="utf-8")
            self.assertEqual(
                main(
                    [
                        "diff-sql",
                        str(s_old),
                        str(s_new),
                        "--fail-on-breaking",
                        "--migration-out",
                        str(tmp_path / "mig.sql"),
                        "--html",
                        str(tmp_path / "sql.html"),
                    ]
                ),
                1,
            )
            self.assertTrue((tmp_path / "mig.sql").is_file())
            self.assertTrue((tmp_path / "sql.html").is_file())

            # --fail-on-changes on Markdown diff.
            m_old = tmp_path / "a.md"
            m_new = tmp_path / "b.md"
            m_old.write_text("# A\nhello\n", encoding="utf-8")
            m_new.write_text("# A\nworld\n", encoding="utf-8")
            self.assertEqual(main(["diff-md", str(m_old), str(m_new), "--fail-on-changes", "--json", str(tmp_path / "m.json")]), 1)
            self.assertEqual(main(["diff-md", str(m_old), str(m_old), "--fail-on-changes", "--json", str(tmp_path / "m2.json")]), 0)

            # clean command outputs file & JSON and preserves unique body lines on 2-page docs.
            noisy = tmp_path / "noisy.txt"
            noisy.write_text("Header\nBody 1\nPage 1 of 2\n\fHeader\nBody 2\nPage 2 of 2\n", encoding="utf-8")
            self.assertEqual(
                main(["clean", str(noisy), "-o", str(tmp_path / "cleaned.txt"), "--json", str(tmp_path / "clean.json")]),
                0,
            )
            cleaned_out = (tmp_path / "cleaned.txt").read_text(encoding="utf-8")
            self.assertIn("Body 1", cleaned_out)
            self.assertIn("Body 2", cleaned_out)
            self.assertNotIn("Header", cleaned_out)
            self.assertNotIn("Page 1 of 2", cleaned_out)

            # Missing file exits 2 cleanly.
            self.assertEqual(main(["clean", str(tmp_path / "does_not_exist.txt")]), 2)


if __name__ == "__main__":
    unittest.main()
