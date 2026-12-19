"""Command-line interface for structured-diff-surgeon."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .cleaners import CleanConfig, clean_document
from .demo_data import (
    DEMO_JSON_NEW,
    DEMO_JSON_OLD,
    DEMO_MD_NEW,
    DEMO_MD_OLD,
    DEMO_NOISY_DOC,
    DEMO_SQL_NEW,
    DEMO_SQL_OLD,
)
from .json_diff import diff_json
from .md_diff import diff_markdown
from .reporter import (
    render_clean_html,
    render_clean_markdown,
    render_combined_html,
    render_combined_markdown,
    render_json_diff_html,
    render_json_diff_markdown,
    render_md_diff_html,
    render_md_diff_markdown,
    render_sql_diff_html,
    render_sql_diff_markdown,
)
from .sql_diff import diff_sql_ddl


def _write_text(path: str | Path, content: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _parse_id_keys(raw: str) -> tuple[str, ...]:
    keys = tuple(k.strip() for k in raw.split(",") if k.strip())
    return keys or ("id",)


def _cmd_clean(args: argparse.Namespace) -> int:
    text = _read_text(args.input)
    cfg = CleanConfig(
        min_repeat=args.min_repeat,
        normalize_inline_timestamps=args.normalize_inline_ts,
    )
    report = clean_document(text, cfg)
    if args.output:
        _write_text(args.output, report.cleaned_text + "\n")
    if args.md:
        _write_text(args.md, render_clean_markdown(report))
    if args.html:
        _write_text(args.html, render_clean_html(report))
    if args.json:
        _write_text(args.json, json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    if not (args.output or args.md or args.html or args.json):
        sys.stdout.write(render_clean_markdown(report))
    else:
        print(
            f"[clean] {report.original_lines} -> {report.cleaned_lines} lines "
            f"(-{report.lines_removed}, {report.compression_ratio * 100:.1f}% char compression, "
            f"ansi={report.ansi_codes_removed}, hyphens={report.hyphenations_fixed})"
        )
    return 0


def _cmd_diff_md(args: argparse.Namespace) -> int:
    old_text = _read_text(args.old)
    new_text = _read_text(args.new)
    report = diff_markdown(
        old_text,
        new_text,
        old_label=Path(args.old).name,
        new_label=Path(args.new).name,
        pre_clean=args.clean,
    )
    md_out = render_md_diff_markdown(report)
    if args.md:
        _write_text(args.md, md_out)
    if args.html:
        _write_text(args.html, render_md_diff_html(report))
    if args.json:
        _write_text(args.json, json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    if not (args.md or args.html or args.json):
        sys.stdout.write(md_out)
    else:
        s = report.summary()
        print(
            f"[diff-md] sections={s['total_sections']} added={s['added']} removed={s['removed']} "
            f"modified={s['modified']} moved={s['moved']} table_cells={s['table_cell_changes']} "
            f"code_blocks={s['code_blocks_changed']}"
        )
    if args.fail_on_changes and report.has_changes:
        return 1
    return 0


def _cmd_diff_json(args: argparse.Namespace) -> int:
    old_data = json.loads(_read_text(args.old))
    new_data = json.loads(_read_text(args.new))
    report = diff_json(
        old_data,
        new_data,
        abs_tol=args.abs_tol,
        rel_tol=args.rel_tol,
        id_keys=_parse_id_keys(args.id_keys),
        old_label=Path(args.old).name,
        new_label=Path(args.new).name,
    )
    md_out = render_json_diff_markdown(report)
    if args.md:
        _write_text(args.md, md_out)
    if args.html:
        _write_text(args.html, render_json_diff_html(report))
    if args.json:
        _write_text(args.json, json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    if not (args.md or args.html or args.json):
        sys.stdout.write(md_out)
    else:
        s = report.summary()
        print(
            f"[diff-json] total={s['total']} breaking={s['breaking']} warning={s['warning']} "
            f"non_breaking={s['non_breaking']} reordered_arrays={s['reordered_arrays']}"
        )
    if args.fail_on_breaking and report.has_breaking:
        return 1
    return 0


def _cmd_diff_sql(args: argparse.Namespace) -> int:
    old_sql = _read_text(args.old)
    new_sql = _read_text(args.new)
    report = diff_sql_ddl(
        old_sql,
        new_sql,
        old_label=Path(args.old).name,
        new_label=Path(args.new).name,
    )
    md_out = render_sql_diff_markdown(report)
    if args.md:
        _write_text(args.md, md_out)
    if args.html:
        _write_text(args.html, render_sql_diff_html(report))
    if args.json:
        _write_text(args.json, json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n")
    if args.migration_out:
        _write_text(args.migration_out, report.migration_script())
    if not (args.md or args.html or args.json or args.migration_out):
        sys.stdout.write(md_out)
    else:
        s = report.summary()
        print(
            f"[diff-sql] tables={s['tables_old']}->{s['tables_new']} total={s['total']} "
            f"breaking={s['breaking']} warning={s['warning']} non_breaking={s['non_breaking']}"
        )
    if args.fail_on_breaking and report.has_breaking:
        return 1
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save sample fixtures for easy inspection & re-running CLI commands.
    _write_text(out_dir / "sample_noisy.txt", DEMO_NOISY_DOC)
    _write_text(out_dir / "sample_old.md", DEMO_MD_OLD)
    _write_text(out_dir / "sample_new.md", DEMO_MD_NEW)
    _write_text(out_dir / "sample_old.json", json.dumps(DEMO_JSON_OLD, ensure_ascii=False, indent=2) + "\n")
    _write_text(out_dir / "sample_new.json", json.dumps(DEMO_JSON_NEW, ensure_ascii=False, indent=2) + "\n")
    _write_text(out_dir / "sample_old.sql", DEMO_SQL_OLD)
    _write_text(out_dir / "sample_new.sql", DEMO_SQL_NEW)

    clean_rep = clean_document(DEMO_NOISY_DOC)
    md_rep = diff_markdown(DEMO_MD_OLD, DEMO_MD_NEW, old_label="spec_v1.md", new_label="spec_v2.md")
    json_rep = diff_json(
        DEMO_JSON_OLD,
        DEMO_JSON_NEW,
        abs_tol=1e-5,
        id_keys=("id",),
        old_label="api_v1.json",
        new_label="api_v2.json",
    )
    sql_rep = diff_sql_ddl(DEMO_SQL_OLD, DEMO_SQL_NEW, old_label="schema_v1.sql", new_label="schema_v2.sql")

    _write_text(out_dir / "sample_cleaned.txt", clean_rep.cleaned_text + "\n")
    _write_text(out_dir / "migration_v1_to_v2.sql", sql_rep.migration_script())
    _write_text(
        out_dir / "demo_summary.md",
        render_combined_markdown(
            clean_report=clean_rep,
            md_report=md_rep,
            json_report=json_rep,
            sql_report=sql_rep,
        ),
    )
    _write_text(
        out_dir / "demo_report.html",
        render_combined_html(
            clean_report=clean_rep,
            md_report=md_rep,
            json_report=json_rep,
            sql_report=sql_rep,
        ),
    )

    ms = md_rep.summary()
    js = json_rep.summary()
    ss = sql_rep.summary()
    print(f"Demo artifacts written to: {out_dir}")
    print(
        f"  [clean]     {clean_rep.original_lines} -> {clean_rep.cleaned_lines} lines "
        f"(-{clean_rep.lines_removed}, {clean_rep.compression_ratio * 100:.1f}% char compression, "
        f"ansi={clean_rep.ansi_codes_removed}, hyphens={clean_rep.hyphenations_fixed})"
    )
    print(
        f"  [diff-md]   sections={ms['total_sections']} added={ms['added']} removed={ms['removed']} "
        f"modified={ms['modified']} moved={ms['moved']} table_cells={ms['table_cell_changes']} "
        f"code_blocks={ms['code_blocks_changed']}"
    )
    print(
        f"  [diff-json] total={js['total']} breaking={js['breaking']} warning={js['warning']} "
        f"non_breaking={js['non_breaking']} reordered_arrays={js['reordered_arrays']}"
    )
    print(
        f"  [diff-sql]  tables={ss['tables_old']}->{ss['tables_new']} total={ss['total']} "
        f"breaking={ss['breaking']} warning={ss['warning']} non_breaking={ss['non_breaking']}"
    )
    print(f"  [reports]   {out_dir / 'demo_summary.md'} | {out_dir / 'demo_report.html'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diffsurgeon",
        description="Semantic diff & noise cleanup surgeon for long docs, Markdown, JSON, and SQL DDL.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_clean = sub.add_parser("clean", help="Strip headers/footers, page numbers, timestamps, ANSI codes, and boilerplate.")
    p_clean.add_argument("input", help="Path to noisy input document.")
    p_clean.add_argument("-o", "--output", help="Write cleaned document to path.")
    p_clean.add_argument("--md", help="Write Markdown cleanup report to path.")
    p_clean.add_argument("--html", help="Write zero-CDN HTML report to path.")
    p_clean.add_argument("--json", help="Write JSON report to path.")
    p_clean.add_argument("--min-repeat", type=int, default=3, help="Min repetitions for running chrome detection (default: 3).")
    p_clean.add_argument("--normalize-inline-ts", action="store_true", help="Replace inline timestamps with <TIMESTAMP>.")
    p_clean.set_defaults(func=_cmd_clean)

    p_md = sub.add_parser("diff-md", help="Heading-tree, code-block, and table-aware Markdown semantic diff.")
    p_md.add_argument("old", help="Old Markdown file.")
    p_md.add_argument("new", help="New Markdown file.")
    p_md.add_argument("--clean", action="store_true", help="Run document cleaner on both inputs before diffing.")
    p_md.add_argument("--md", help="Write Markdown PR summary to path.")
    p_md.add_argument("--html", help="Write zero-CDN HTML Diff Viewer to path.")
    p_md.add_argument("--json", help="Write JSON diff report to path.")
    p_md.add_argument("--fail-on-changes", action="store_true", help="Exit 1 if any semantic changes are found.")
    p_md.set_defaults(func=_cmd_diff_md)

    p_json = sub.add_parser("diff-json", help="Structural RFC 6902 JSON diff with breaking-change detection.")
    p_json.add_argument("old", help="Old JSON file.")
    p_json.add_argument("new", help="New JSON file.")
    p_json.add_argument("--abs-tol", type=float, default=0.0, help="Absolute numeric tolerance (default: 0.0).")
    p_json.add_argument("--rel-tol", type=float, default=0.0, help="Relative numeric tolerance (default: 0.0).")
    p_json.add_argument("--id-keys", default="id", help="Comma-separated object keys used to match array items (default: id).")
    p_json.add_argument("--md", help="Write Markdown PR summary to path.")
    p_json.add_argument("--html", help="Write zero-CDN HTML Diff Viewer to path.")
    p_json.add_argument("--json", help="Write JSON diff report to path.")
    p_json.add_argument("--fail-on-breaking", action="store_true", help="Exit 1 if breaking changes are detected.")
    p_json.set_defaults(func=_cmd_diff_json)

    p_sql = sub.add_parser("diff-sql", help="SQL DDL schema diff with breaking flags and safe migration hints.")
    p_sql.add_argument("old", help="Old SQL DDL file.")
    p_sql.add_argument("new", help="New SQL DDL file.")
    p_sql.add_argument("--md", help="Write Markdown PR summary to path.")
    p_sql.add_argument("--html", help="Write zero-CDN HTML Diff Viewer to path.")
    p_sql.add_argument("--json", help="Write JSON diff report to path.")
    p_sql.add_argument("--migration-out", help="Write generated safe migration SQL to path.")
    p_sql.add_argument("--fail-on-breaking", action="store_true", help="Exit 1 if breaking schema changes are detected.")
    p_sql.set_defaults(func=_cmd_diff_sql)

    p_demo = sub.add_parser("demo", help="Generate full showcase outputs across clean, diff-md, diff-json, and diff-sql.")
    p_demo.add_argument("--out-dir", default="demo_out", help="Directory for generated demo artifacts (default: demo_out).")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 2
        return code

    try:
        return int(args.func(args))
    except (FileNotFoundError, json.JSONDecodeError, OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
