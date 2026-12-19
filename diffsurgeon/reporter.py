"""Markdown PR summary & zero-CDN interactive side-by-side HTML Diff Viewer."""

from __future__ import annotations

import difflib
import html
import json
from typing import Any

from .cleaners import CleanReport
from .json_diff import JsonDiffReport
from .md_diff import MdDiffReport
from .sql_diff import SqlDiffReport


def _esc(value: Any) -> str:
    """Strictly HTML-escape any value including quotes."""
    return html.escape(str(value), quote=True)


def _md_cell(value: Any, max_len: int = 80) -> str:
    """Format a compact Markdown table cell with escaped pipes and newlines."""
    text = str(value).replace("\r", "").replace("\n", " ↵ ").replace("|", r"\|")
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def _fmt_json_val(has_val: bool, value: Any, max_len: int = 64) -> str:
    if not has_val:
        return "—"
    raw = json.dumps(value, ensure_ascii=False)
    if len(raw) > max_len:
        raw = raw[: max_len - 1] + "…"
    return raw


def _severity_md_badge(severity: str) -> str:
    mapping = {
        "BREAKING": "🔴 `BREAKING`",
        "WARNING": "🟡 `WARNING`",
        "NON_BREAKING": "🟢 `NON_BREAKING`",
        "ADDED": "🟢 `ADDED`",
        "REMOVED": "🔴 `REMOVED`",
        "MODIFIED": "🟡 `MODIFIED`",
        "MOVED": "🔵 `MOVED`",
        "MOVED_MODIFIED": "🟣 `MOVED_MODIFIED`",
        "UNCHANGED": "⚪ `UNCHANGED`",
    }
    return mapping.get(severity, f"`{severity}`")


# ---------------------------------------------------------------------------
# Markdown PR Summary Renderers
# ---------------------------------------------------------------------------


def render_clean_markdown(report: CleanReport, title: str = "Document Cleanup Report") -> str:
    pct_chars = report.compression_ratio * 100
    pct_lines = report.line_reduction_ratio * 100
    lines = [
        f"# {title}",
        "",
        "| Metric | Before | After | Removed / Fixed | Ratio |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| Lines | {report.original_lines} | {report.cleaned_lines} | {report.lines_removed} | {pct_lines:.1f}% |",
        f"| Characters | {report.original_chars} | {report.cleaned_chars} | {report.chars_removed} | {pct_chars:.1f}% |",
        f"| ANSI codes | — | — | {report.ansi_codes_removed} | — |",
        f"| Broken hyphenations | — | — | {report.hyphenations_fixed} | — |",
        f"| Form feeds (`\\f`) | — | — | {report.form_feeds_removed} | — |",
        "",
        "## Removal Breakdown",
        "",
        "| Category | Lines Removed |",
        "| --- | ---: |",
    ]
    for cat, count in report.removed_breakdown.items():
        lines.append(f"| `{cat}` | {count} |")

    if report.detected_headers or report.detected_footers or report.detected_boilerplate:
        lines.extend(["", "## Auto-Detected Chrome & Boilerplate", ""])
        if report.detected_headers:
            lines.append("- **Running headers:** " + ", ".join(f"`{_md_cell(h)}`" for h in report.detected_headers))
        if report.detected_footers:
            lines.append("- **Running footers:** " + ", ".join(f"`{_md_cell(f)}`" for f in report.detected_footers))
        if report.detected_boilerplate:
            lines.append(
                "- **Boilerplate lines:** " + ", ".join(f"`{_md_cell(b)}`" for b in report.detected_boilerplate)
            )

    if report.removed_samples:
        lines.extend(
            [
                "",
                "## Sample Removed Lines",
                "",
                "| Line | Category | Content |",
                "| ---: | --- | --- |",
            ]
        )
        for sample in report.removed_samples[:15]:
            lines.append(
                f"| {sample['line']} | `{sample['category']}` | `{_md_cell(sample['content'], 72)}` |"
            )

    return "\n".join(lines).rstrip() + "\n"


def render_md_diff_markdown(report: MdDiffReport, title: str = "Markdown Semantic Diff") -> str:
    s = report.summary()
    lines = [
        f"# {title}",
        "",
        f"> `{report.old_label}` → `{report.new_label}`",
        "",
        "| Sections | Added | Removed | Modified | Moved | Table Cell Δ | Code Blocks Δ | Unchanged |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {s['total_sections']} | {s['added']} | {s['removed']} | {s['modified']} | {s['moved']} | {s['table_cell_changes']} | {s['code_blocks_changed']} | {s['unchanged']} |",
        "",
    ]
    if report.clean_old or report.clean_new:
        lines.append("## Pre-Clean Summary")
        lines.append("")
        if report.clean_old:
            lines.append(
                f"- `{report.old_label}`: removed {report.clean_old.lines_removed} lines ({report.clean_old.compression_ratio * 100:.1f}% char reduction)"
            )
        if report.clean_new:
            lines.append(
                f"- `{report.new_label}`: removed {report.clean_new.lines_removed} lines ({report.clean_new.compression_ratio * 100:.1f}% char reduction)"
            )
        lines.append("")

    lines.extend(
        [
            "## Section Overview",
            "",
            "| Status | Heading Path | Move / Rename | Table Δ | Code Δ | Prose Δ |",
            "| --- | --- | --- | ---: | ---: | ---: |",
        ]
    )
    for sec in report.sections:
        path_disp = sec.path_new or sec.path_old or sec.title
        move_note = "—"
        if sec.is_moved:
            move_note = f"`#{sec.order_old}` → `#{sec.order_new}`"
        if sec.renamed_from:
            extra = f"renamed from `{_md_cell(sec.renamed_from, 30)}`"
            move_note = extra if move_note == "—" else f"{move_note}; {extra}"
        tbl_delta = sum(
            len(t.cell_changes) + len(t.added_rows) + len(t.removed_rows) + len(t.added_columns) + len(t.removed_columns)
            for t in sec.table_diffs
            if t.status != "UNCHANGED"
        )
        code_delta = sum(1 for c in sec.code_diffs if c.status != "UNCHANGED")
        prose_delta = sum(1 for p in sec.prose_diff if p.tag != "equal")
        lines.append(
            f"| {_severity_md_badge(sec.status)} | {_md_cell(path_disp, 52)} | {move_note} | {tbl_delta} | {code_delta} | {prose_delta} |"
        )

    # Cell-level table diffs.
    table_entries = [
        (sec, td)
        for sec in report.sections
        for td in sec.table_diffs
        if td.status != "UNCHANGED"
    ]
    if table_entries:
        lines.extend(["", "## Table Cell-Level Diffs", ""])
        for sec, td in table_entries:
            lines.append(f"### {sec.title} (table #{td.table_index + 1}, `{td.status}`)")
            lines.append("")
            if td.added_columns:
                lines.append("- **Added columns:** " + ", ".join(f"`{c}`" for c in td.added_columns))
            if td.removed_columns:
                lines.append("- **Removed columns:** " + ", ".join(f"`{c}`" for c in td.removed_columns))
            if td.cell_changes:
                lines.extend(
                    [
                        "",
                        "| Row Key | Column | Old | New |",
                        "| --- | --- | --- | --- |",
                    ]
                )
                for cc in td.cell_changes:
                    lines.append(
                        f"| `{_md_cell(cc.row_key, 30)}` | `{_md_cell(cc.column, 24)}` | `{_md_cell(cc.old_value, 40)}` | `{_md_cell(cc.new_value, 40)}` |"
                    )
            if td.added_rows:
                lines.append(f"- **Added rows ({len(td.added_rows)}):** " + ", ".join(f"`{' | '.join(r)}`" for r in td.added_rows[:5]))
            if td.removed_rows:
                lines.append(f"- **Removed rows ({len(td.removed_rows)}):** " + ", ".join(f"`{' | '.join(r)}`" for r in td.removed_rows[:5]))
            lines.append("")

    # Code block diffs.
    code_entries = [
        (sec, cd)
        for sec in report.sections
        for cd in sec.code_diffs
        if cd.status != "UNCHANGED"
    ]
    if code_entries:
        lines.extend(["", "## Code Block Diffs", ""])
        for sec, cd in code_entries:
            lines.append(f"### {sec.title} (`{cd.language or 'text'}`, `{cd.status}`)")
            lines.append("")
            lines.append("```diff")
            lines.extend(cd.diff_lines)
            lines.append("```")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_json_diff_markdown(report: JsonDiffReport, title: str = "JSON Structural Diff") -> str:
    s = report.summary()
    lines = [
        f"# {title}",
        "",
        f"> `{report.old_label}` → `{report.new_label}` (abs_tol=`{report.abs_tol}`, rel_tol=`{report.rel_tol}`, id_keys=`{', '.join(report.id_keys)}`)",
        "",
        "| Total | 🔴 Breaking | 🟡 Warning | 🟢 Non-Breaking | Add | Remove | Replace | Reordered Arrays |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        f"| {s['total']} | {s['breaking']} | {s['warning']} | {s['non_breaking']} | {s['add']} | {s['remove']} | {s['replace']} | {s['reordered_arrays']} |",
        "",
    ]
    if report.changes:
        lines.extend(
            [
                "## Structural Changes (RFC 6902)",
                "",
                "| Severity | Op | RFC 6902 Path | Semantic Path | Old | New | Reason |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for ch in report.changes:
            lines.append(
                f"| {_severity_md_badge(ch.severity)} | `{ch.op}` | `{_md_cell(ch.path or '/', 36)}` | `{_md_cell(ch.semantic_path, 40)}` | `{_md_cell(_fmt_json_val(ch.has_old, ch.old_value), 32)}` | `{_md_cell(_fmt_json_val(ch.has_new, ch.new_value), 32)}` | {_md_cell(ch.reason, 42)} |"
            )
    else:
        lines.append("No structural differences detected.")

    if report.reordered_arrays:
        lines.extend(["", "## Reordered Keyed Arrays", ""])
        for item in report.reordered_arrays:
            lines.append(
                f"- `{item['path']}` (key=`{item['key']}`): `{item['old_order']}` → `{item['new_order']}`"
            )
    return "\n".join(lines).rstrip() + "\n"


def render_sql_diff_markdown(report: SqlDiffReport, title: str = "SQL DDL Schema Diff") -> str:
    s = report.summary()
    lines = [
        f"# {title}",
        "",
        f"> `{report.old_label}` → `{report.new_label}`",
        "",
        "| Tables (Old → New) | Changes | 🔴 Breaking | 🟡 Warning | 🟢 Non-Breaking |",
        "| :---: | ---: | ---: | ---: | ---: |",
        f"| {s['tables_old']} → {s['tables_new']} | {s['total']} | {s['breaking']} | {s['warning']} | {s['non_breaking']} |",
        "",
    ]
    if report.changes:
        lines.extend(
            [
                "## Schema Changes",
                "",
                "| Severity | Kind | Target | Old | New | Safe Migration Hint |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for ch in report.changes:
            target = f"{ch.table}.{ch.column}" if ch.column else ch.table
            lines.append(
                f"| {_severity_md_badge(ch.severity)} | `{ch.kind}` | `{target}` | `{_md_cell(ch.old_value or '—', 28)}` | `{_md_cell(ch.new_value or '—', 28)}` | {_md_cell(ch.hint, 64)} |"
            )
        lines.extend(["", "## Generated Safe Migration SQL", "", "```sql", report.migration_script().rstrip(), "```"])
    else:
        lines.append("No schema differences detected.")
    return "\n".join(lines).rstrip() + "\n"


def render_combined_markdown(
    *,
    clean_report: CleanReport | None = None,
    md_report: MdDiffReport | None = None,
    json_report: JsonDiffReport | None = None,
    sql_report: SqlDiffReport | None = None,
    title: str = "structured-diff-surgeon Demo Report",
) -> str:
    parts = [f"# {title}", "", "纯 Python 3.10+ 标准库驱动 · 零外部依赖 · 文档清洗与语义 Diff 报告", ""]
    if clean_report is not None:
        parts.append(render_clean_markdown(clean_report, "1. Document Cleanup (长文档噪声清洗)"))
    if md_report is not None:
        parts.append(render_md_diff_markdown(md_report, "2. Markdown Semantic Diff (章节移动 / 表格单元格 / 代码块)"))
    if json_report is not None:
        parts.append(render_json_diff_markdown(json_report, "3. JSON Structural Diff (RFC 6902 / 破坏性变更检测)"))
    if sql_report is not None:
        parts.append(render_sql_diff_markdown(sql_report, "4. SQL DDL Schema Diff (结构变更 / 安全迁移建议)"))
    return "\n---\n\n".join(parts).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Zero-CDN Interactive Side-by-Side HTML Diff Viewer
# ---------------------------------------------------------------------------

_CSS = """
:root {
  --bg: #0b0f17;
  --surface: #121826;
  --surface-2: #182132;
  --border: #253248;
  --text: #e6edf7;
  --muted: #92a2bd;
  --accent: #60a5fa;
  --add-bg: rgba(34, 197, 94, 0.14);
  --add-line: #4ade80;
  --rem-bg: rgba(244, 63, 94, 0.15);
  --rem-line: #fb7185;
  --mod-bg: rgba(245, 158, 11, 0.14);
  --mod-line: #fbbf24;
  --mov-bg: rgba(96, 165, 250, 0.16);
  --mov-line: #60a5fa;
  --movmod-bg: rgba(192, 132, 252, 0.16);
  --movmod-line: #c084fc;
  --brk-bg: rgba(239, 68, 68, 0.22);
  --brk-fg: #fca5a5;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
[data-theme="light"] {
  --bg: #f6f8fb;
  --surface: #ffffff;
  --surface-2: #eef2f7;
  --border: #d7e0ec;
  --text: #162033;
  --muted: #586982;
  --accent: #2563eb;
  --add-bg: rgba(22, 163, 74, 0.11);
  --add-line: #15803d;
  --rem-bg: rgba(225, 29, 72, 0.10);
  --rem-line: #be123c;
  --mod-bg: rgba(217, 119, 6, 0.11);
  --mod-line: #b45309;
  --mov-bg: rgba(37, 99, 235, 0.11);
  --mov-line: #1d4ed8;
  --movmod-bg: rgba(126, 34, 206, 0.11);
  --movmod-line: #7e22ce;
  --brk-bg: rgba(220, 38, 38, 0.13);
  --brk-fg: #b91c1c;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: var(--sans);
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
  transition: background 0.2s, color 0.2s;
}
.topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  padding: 12px 20px;
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
}
.brand { display: flex; align-items: center; gap: 10px; }
.brand-title { font-size: 16px; font-weight: 700; letter-spacing: -0.01em; }
.brand-sub { font-size: 12px; color: var(--muted); }
.controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.btn, .pill {
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  padding: 5px 11px;
  border-radius: 7px;
  font-size: 12px;
  cursor: pointer;
  font-family: var(--sans);
  transition: border-color 0.15s, background 0.15s;
}
.btn:hover, .pill:hover { border-color: var(--accent); }
.btn.active, .pill.active {
  background: var(--accent);
  color: #ffffff;
  border-color: var(--accent);
  font-weight: 600;
}
.search {
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text);
  padding: 5px 10px;
  border-radius: 7px;
  font-size: 12px;
  min-width: 190px;
}
.container { max-width: 1440px; margin: 0 auto; padding: 18px 20px 48px; }
.tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
.tab-panel { display: none; }
.tab-panel.active { display: block; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
  margin-bottom: 16px;
  overflow: hidden;
}
.card-title { font-size: 15px; font-weight: 700; margin: 0 0 10px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.metric {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 10px 12px;
}
.metric-val { font-size: 20px; font-weight: 700; font-family: var(--mono); }
.metric-lbl { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.svg-bar-wrap { margin: 8px 0 4px; }
.legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted); margin-top: 6px; }
.legend-dot { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }
.filter-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; align-items: center; }
.badge {
  display: inline-block;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
  letter-spacing: 0.03em;
  font-family: var(--mono);
  text-transform: uppercase;
  white-space: nowrap;
}
.b-BREAKING, .b-REMOVED { background: var(--brk-bg); color: var(--brk-fg); border: 1px solid var(--rem-line); }
.b-WARNING, .b-MODIFIED { background: var(--mod-bg); color: var(--mod-line); border: 1px solid var(--mod-line); }
.b-NON_BREAKING, .b-ADDED { background: var(--add-bg); color: var(--add-line); border: 1px solid var(--add-line); }
.b-MOVED { background: var(--mov-bg); color: var(--mov-line); border: 1px solid var(--mov-line); }
.b-MOVED_MODIFIED { background: var(--movmod-bg); color: var(--movmod-line); border: 1px solid var(--movmod-line); }
.b-UNCHANGED { background: var(--surface-2); color: var(--muted); border: 1px solid var(--border); }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th, .data-table td {
  border-bottom: 1px solid var(--border);
  padding: 7px 10px;
  text-align: left;
  vertical-align: top;
}
.data-table th { background: var(--surface-2); color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; }
.data-table code { font-family: var(--mono); font-size: 11.5px; word-break: break-word; }
.table-scroll { overflow-x: auto; }
.sbs-grid {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--mono);
  font-size: 12px;
  table-layout: fixed;
}
.sbs-grid th {
  background: var(--surface-2);
  color: var(--muted);
  font-size: 11px;
  padding: 6px 10px;
  text-align: left;
  border-bottom: 1px solid var(--border);
}
.sbs-grid td {
  padding: 2px 8px;
  vertical-align: top;
  white-space: pre-wrap;
  word-break: break-word;
  border-bottom: 1px solid rgba(128, 128, 128, 0.12);
}
.sbs-grid td.ln {
  width: 44px;
  color: var(--muted);
  text-align: right;
  user-select: none;
  border-right: 1px solid var(--border);
  background: var(--surface-2);
}
.sbs-grid td.code-old { width: calc(50% - 44px); border-right: 1px solid var(--border); }
.sbs-grid td.code-new { width: calc(50% - 44px); }
tr.row-add td.code-new { background: var(--add-bg); color: var(--add-line); }
tr.row-rem td.code-old { background: var(--rem-bg); color: var(--rem-line); }
tr.row-mod td.code-old { background: var(--rem-bg); color: var(--rem-line); }
tr.row-mod td.code-new { background: var(--add-bg); color: var(--add-line); }
body.collapse-unchanged .unchanged-item { display: none !important; }
.sec-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  margin-bottom: 12px;
  overflow: hidden;
}
.sec-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 14px;
  background: var(--surface-2);
  cursor: pointer;
  flex-wrap: wrap;
}
.sec-body { padding: 12px 14px; }
.sec-card.collapsed .sec-body { display: none; }
pre.code-box {
  margin: 8px 0 0;
  padding: 12px;
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow-x: auto;
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-word;
}
.diff-ln-add { color: var(--add-line); background: var(--add-bg); display: block; padding: 0 4px; }
.diff-ln-rem { color: var(--rem-line); background: var(--rem-bg); display: block; padding: 0 4px; }
.diff-ln-hdr { color: var(--accent); display: block; padding: 0 4px; font-weight: 600; }
.muted { color: var(--muted); font-size: 12px; }
.hidden-filter { display: none !important; }
.footer-note { text-align: center; font-size: 11px; color: var(--muted); margin-top: 24px; }
"""

_JS = """
(function() {
  "use strict";
  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  window.diffSurgeonEsc = esc;

  var root = document.documentElement;
  try {
    var savedTheme = window.localStorage.getItem("sds-theme");
    if (savedTheme === "light" || savedTheme === "dark") {
      root.setAttribute("data-theme", savedTheme);
    }
  } catch (e) {}

  var themeBtn = document.getElementById("theme-toggle");
  function syncThemeLabel() {
    if (!themeBtn) return;
    themeBtn.textContent = root.getAttribute("data-theme") === "light" ? "Dark Theme" : "Light Theme";
  }
  syncThemeLabel();
  if (themeBtn) {
    themeBtn.addEventListener("click", function() {
      var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      root.setAttribute("data-theme", next);
      try { window.localStorage.setItem("sds-theme", next); } catch (e) {}
      syncThemeLabel();
    });
  }

  var collapseBtn = document.getElementById("collapse-toggle");
  if (collapseBtn) {
    collapseBtn.addEventListener("click", function() {
      var active = document.body.classList.toggle("collapse-unchanged");
      collapseBtn.classList.toggle("active", active);
      collapseBtn.textContent = active ? "Show Unchanged" : "Collapse Unchanged";
    });
  }

  var expandAllBtn = document.getElementById("expand-all");
  if (expandAllBtn) {
    expandAllBtn.addEventListener("click", function() {
      var cards = document.querySelectorAll(".sec-card");
      for (var i = 0; i < cards.length; i++) cards[i].classList.remove("collapsed");
    });
  }
  var collapseAllBtn = document.getElementById("collapse-all");
  if (collapseAllBtn) {
    collapseAllBtn.addEventListener("click", function() {
      var cards = document.querySelectorAll(".sec-card");
      for (var i = 0; i < cards.length; i++) cards[i].classList.add("collapsed");
    });
  }

  document.addEventListener("click", function(ev) {
    var hdr = ev.target.closest ? ev.target.closest(".sec-header") : null;
    if (hdr && hdr.parentElement) {
      hdr.parentElement.classList.toggle("collapsed");
    }
    var tabBtn = ev.target.closest ? ev.target.closest("[data-tab-target]") : null;
    if (tabBtn) {
      var targetId = tabBtn.getAttribute("data-tab-target");
      var btns = document.querySelectorAll("[data-tab-target]");
      for (var i = 0; i < btns.length; i++) {
        btns[i].classList.toggle("active", btns[i] === tabBtn);
      }
      var panels = document.querySelectorAll(".tab-panel");
      for (var j = 0; j < panels.length; j++) {
        panels[j].classList.toggle("active", panels[j].id === targetId);
      }
    }
    var filterBtn = ev.target.closest ? ev.target.closest("[data-filter]") : null;
    if (filterBtn) {
      var bar = filterBtn.closest(".filter-bar");
      var scope = filterBtn.closest(".tab-panel") || document;
      var val = filterBtn.getAttribute("data-filter");
      if (bar) {
        var peers = bar.querySelectorAll("[data-filter]");
        for (var k = 0; k < peers.length; k++) {
          peers[k].classList.toggle("active", peers[k] === filterBtn);
        }
      }
      var items = scope.querySelectorAll("[data-status]");
      for (var m = 0; m < items.length; m++) {
        var st = items[m].getAttribute("data-status") || "";
        var match = (val === "ALL") || st.indexOf(val) !== -1;
        items[m].classList.toggle("hidden-filter", !match);
      }
    }
  });

  var searchInput = document.getElementById("global-search");
  if (searchInput) {
    searchInput.addEventListener("input", function() {
      var q = searchInput.value.trim().toLowerCase();
      var items = document.querySelectorAll("[data-searchable]");
      for (var i = 0; i < items.length; i++) {
        var text = (items[i].textContent || "").toLowerCase();
        items[i].style.display = (!q || text.indexOf(q) !== -1) ? "" : "none";
      }
    });
  }
})();
"""


def _svg_stacked_bar(segments: list[tuple[str, int, str]]) -> str:
    """Build a crisp inline SVG stacked proportional summary bar (zero external deps)."""
    total = sum(v for _, v, _ in segments)
    if total <= 0:
        return (
            '<div class="svg-bar-wrap">'
            '<svg viewBox="0 0 600 18" width="100%" height="18" role="img" aria-label="Empty summary bar">'
            '<rect x="0" y="0" width="600" height="18" rx="6" fill="var(--surface-2)"/>'
            '</svg></div>'
        )
    x = 0.0
    rects: list[str] = []
    for label, count, color in segments:
        if count <= 0:
            continue
        w = (count / total) * 600.0
        rects.append(
            f'<rect x="{x:.2f}" y="0" width="{max(w, 1.5):.2f}" height="18" fill="{_esc(color)}">'
            f"<title>{_esc(label)}: {count}</title></rect>"
        )
        x += w
    legend = "".join(
        f'<span><i class="legend-dot" style="background:{_esc(color)}"></i>{_esc(label)}: <strong>{count}</strong></span>'
        for label, count, color in segments
        if count > 0
    )
    return (
        '<div class="svg-bar-wrap">'
        '<svg viewBox="0 0 600 18" width="100%" height="18" preserveAspectRatio="none" '
        'style="border-radius:6px;overflow:hidden;display:block" role="img" aria-label="Diff summary distribution">'
        + "".join(rects)
        + "</svg>"
        f'<div class="legend">{legend}</div>'
        "</div>"
    )


def _side_by_side_table(old_text: str, new_text: str, old_label: str, new_label: str) -> str:
    """Build synchronized two-column side-by-side HTML diff grid with strict escaping."""
    old_lines = old_text.replace("\r\n", "\n").split("\n") if old_text else []
    new_lines = new_text.replace("\r\n", "\n").split("\n") if new_text else []
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    rows: list[str] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    f'<tr class="row-eq unchanged-item">'
                    f'<td class="ln">{i1 + offset + 1}</td>'
                    f'<td class="code-old">{_esc(old_lines[i1 + offset])}</td>'
                    f'<td class="ln">{j1 + offset + 1}</td>'
                    f'<td class="code-new">{_esc(new_lines[j1 + offset])}</td>'
                    f"</tr>"
                )
        elif tag == "delete":
            for offset in range(i2 - i1):
                rows.append(
                    f'<tr class="row-rem">'
                    f'<td class="ln">{i1 + offset + 1}</td>'
                    f'<td class="code-old">{_esc(old_lines[i1 + offset])}</td>'
                    f'<td class="ln"></td><td class="code-new"></td>'
                    f"</tr>"
                )
        elif tag == "insert":
            for offset in range(j2 - j1):
                rows.append(
                    f'<tr class="row-add">'
                    f'<td class="ln"></td><td class="code-old"></td>'
                    f'<td class="ln">{j1 + offset + 1}</td>'
                    f'<td class="code-new">{_esc(new_lines[j1 + offset])}</td>'
                    f"</tr>"
                )
        else:
            max_len = max(i2 - i1, j2 - j1)
            for offset in range(max_len):
                has_o = i1 + offset < i2
                has_n = j1 + offset < j2
                o_ln = str(i1 + offset + 1) if has_o else ""
                o_tx = _esc(old_lines[i1 + offset]) if has_o else ""
                n_ln = str(j1 + offset + 1) if has_n else ""
                n_tx = _esc(new_lines[j1 + offset]) if has_n else ""
                rows.append(
                    f'<tr class="row-mod">'
                    f'<td class="ln">{o_ln}</td><td class="code-old">{o_tx}</td>'
                    f'<td class="ln">{n_ln}</td><td class="code-new">{n_tx}</td>'
                    f"</tr>"
                )

    return (
        '<div class="table-scroll"><table class="sbs-grid">'
        f'<thead><tr><th colspan="2">{_esc(old_label)}</th><th colspan="2">{_esc(new_label)}</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


def _render_clean_panel(report: CleanReport) -> str:
    metrics = [
        ("Lines Removed", f"{report.lines_removed} / {report.original_lines}"),
        ("Line Reduction", f"{report.line_reduction_ratio * 100:.1f}%"),
        ("Chars Removed", f"{report.chars_removed} / {report.original_chars}"),
        ("Compression", f"{report.compression_ratio * 100:.1f}%"),
        ("ANSI Stripped", str(report.ansi_codes_removed)),
        ("Hyphens Fixed", str(report.hyphenations_fixed)),
    ]
    m_html = "".join(
        f'<div class="metric"><div class="metric-val">{_esc(v)}</div><div class="metric-lbl">{_esc(k)}</div></div>'
        for k, v in metrics
    )
    bar = _svg_stacked_bar(
        [
            ("Running Headers", report.removed_breakdown.get("running_header", 0), "#60a5fa"),
            ("Running Footers", report.removed_breakdown.get("running_footer", 0), "#818cf8"),
            ("Page Numbers", report.removed_breakdown.get("page_number", 0), "#f59e0b"),
            ("Timestamps", report.removed_breakdown.get("timestamp", 0), "#f43f5e"),
            ("Boilerplate", report.removed_breakdown.get("boilerplate", 0), "#c084fc"),
            ("Blank Collapse", report.removed_breakdown.get("blank_collapse", 0), "#64748b"),
            ("Retained Lines", report.cleaned_lines, "#22c55e"),
        ]
    )
    det_rows = []
    for label, vals in (
        ("Running Headers", report.detected_headers),
        ("Running Footers", report.detected_footers),
        ("Boilerplate", report.detected_boilerplate),
    ):
        for v in vals:
            det_rows.append(
                f'<tr data-searchable="1"><td><span class="badge b-REMOVED">{_esc(label)}</span></td><td><code>{_esc(v)}</code></td></tr>'
            )
    det_html = (
        f'<div class="card"><div class="card-title">Auto-Detected Chrome &amp; Boilerplate</div>'
        f'<div class="table-scroll"><table class="data-table"><thead><tr><th>Type</th><th>Example</th></tr></thead>'
        f'<tbody>{"".join(det_rows)}</tbody></table></div></div>'
        if det_rows
        else ""
    )
    sbs = _side_by_side_table(report.original_text, report.cleaned_text, "Original (Noisy)", "Cleaned Output")
    return (
        f'<div class="card"><div class="card-title">Document Cleanup Metrics</div>'
        f'<div class="metrics-grid">{m_html}</div>{bar}</div>'
        f"{det_html}"
        f'<div class="card"><div class="card-title">Side-by-Side Before / After</div>{sbs}</div>'
    )


def _render_md_panel(report: MdDiffReport) -> str:
    s = report.summary()
    metrics = [
        ("Sections", str(s["total_sections"])),
        ("Added", str(s["added"])),
        ("Removed", str(s["removed"])),
        ("Modified", str(s["modified"])),
        ("Moved", str(s["moved"])),
        ("Table Cell Δ", str(s["table_cell_changes"])),
        ("Code Blocks Δ", str(s["code_blocks_changed"])),
    ]
    m_html = "".join(
        f'<div class="metric"><div class="metric-val">{_esc(v)}</div><div class="metric-lbl">{_esc(k)}</div></div>'
        for k, v in metrics
    )
    bar = _svg_stacked_bar(
        [
            ("Added", s["added"], "#22c55e"),
            ("Removed", s["removed"], "#f43f5e"),
            ("Modified", s["modified"], "#f59e0b"),
            ("Moved", s["moved"], "#60a5fa"),
            ("Unchanged", s["unchanged"], "#475569"),
        ]
    )
    filters = (
        '<div class="filter-bar">'
        '<button class="pill active" data-filter="ALL">All</button>'
        '<button class="pill" data-filter="ADDED">Added</button>'
        '<button class="pill" data-filter="REMOVED">Removed</button>'
        '<button class="pill" data-filter="MODIFIED">Modified</button>'
        '<button class="pill" data-filter="MOVED">Moved</button>'
        '</div>'
    )
    sec_cards: list[str] = []
    for sec in report.sections:
        unch_cls = " unchanged-item" if sec.status == "UNCHANGED" else ""
        collapsed_cls = " collapsed" if sec.status == "UNCHANGED" else ""
        status_attr = sec.status + (" MOVED" if sec.is_moved and "MOVED" not in sec.status else "")
        move_info = ""
        if sec.is_moved:
            move_info = f'<span class="muted">#{sec.order_old} → #{sec.order_new}</span>'
        if sec.renamed_from:
            move_info += f' <span class="muted">(renamed from {_esc(sec.renamed_from)})</span>'

        body_parts: list[str] = []
        for td in sec.table_diffs:
            if td.status == "UNCHANGED":
                continue
            rows_html = []
            for cc in td.cell_changes:
                rows_html.append(
                    f'<tr><td><code>{_esc(cc.row_key)}</code></td><td><code>{_esc(cc.column)}</code></td>'
                    f'<td><span class="diff-ln-rem">{_esc(cc.old_value)}</span></td>'
                    f'<td><span class="diff-ln-add">{_esc(cc.new_value)}</span></td></tr>'
                )
            for ar in td.added_rows:
                rows_html.append(
                    f'<tr><td colspan="3"><span class="badge b-ADDED">ROW ADDED</span></td>'
                    f'<td><code>{_esc(" | ".join(ar))}</code></td></tr>'
                )
            for rr in td.removed_rows:
                rows_html.append(
                    f'<tr><td colspan="2"><span class="badge b-REMOVED">ROW REMOVED</span></td>'
                    f'<td colspan="2"><code>{_esc(" | ".join(rr))}</code></td></tr>'
                )
            col_note = ""
            if td.added_columns:
                col_note += f' <span class="badge b-ADDED">+col: {_esc(", ".join(td.added_columns))}</span>'
            if td.removed_columns:
                col_note += f' <span class="badge b-REMOVED">-col: {_esc(", ".join(td.removed_columns))}</span>'
            body_parts.append(
                f'<div style="margin-bottom:10px"><strong>Table #{td.table_index + 1}</strong> '
                f'<span class="badge b-{_esc(td.status)}">{_esc(td.status)}</span>{col_note}'
                f'<div class="table-scroll" style="margin-top:6px"><table class="data-table">'
                f'<thead><tr><th>Row Key</th><th>Column</th><th>Old</th><th>New</th></tr></thead>'
                f'<tbody>{"".join(rows_html)}</tbody></table></div></div>'
            )

        for cd in sec.code_diffs:
            if cd.status == "UNCHANGED":
                continue
            dl_html = []
            for ln in cd.diff_lines:
                if ln.startswith(("+++", "---", "@@")):
                    dl_html.append(f'<span class="diff-ln-hdr">{_esc(ln)}</span>')
                elif ln.startswith("+"):
                    dl_html.append(f'<span class="diff-ln-add">{_esc(ln)}</span>')
                elif ln.startswith("-"):
                    dl_html.append(f'<span class="diff-ln-rem">{_esc(ln)}</span>')
                else:
                    dl_html.append(_esc(ln) + "\n")
            body_parts.append(
                f'<div style="margin-bottom:10px"><strong>Code Block ({_esc(cd.language or "text")})</strong> '
                f'<span class="badge b-{_esc(cd.status)}">{_esc(cd.status)}</span>'
                f'<pre class="code-box">{"".join(dl_html)}</pre></div>'
            )

        if sec.status != "UNCHANGED":
            body_parts.append(_side_by_side_table(sec.old_text, sec.new_text, report.old_label, report.new_label))
        else:
            body_parts.append('<div class="muted">Section unchanged.</div>')

        path_disp = sec.path_new or sec.path_old or sec.title
        sec_cards.append(
            f'<div class="sec-card{unch_cls}{collapsed_cls}" data-status="{_esc(status_attr)}" data-searchable="1">'
            f'<div class="sec-header"><div><span class="badge b-{_esc(sec.status)}">{_esc(sec.status)}</span> '
            f'<strong>{_esc(path_disp)}</strong> {move_info}</div>'
            f'<span class="muted">toggle</span></div>'
            f'<div class="sec-body">{"".join(body_parts)}</div></div>'
        )

    return (
        f'<div class="card"><div class="card-title">Markdown Semantic Summary '
        f'<span class="muted">{_esc(report.old_label)} → {_esc(report.new_label)}</span></div>'
        f'<div class="metrics-grid">{m_html}</div>{bar}</div>'
        f'<div class="card"><div class="card-title">Section Tree Diff</div>{filters}{"".join(sec_cards)}</div>'
    )


def _render_json_panel(report: JsonDiffReport) -> str:
    s = report.summary()
    metrics = [
        ("Total Changes", str(s["total"])),
        ("Breaking", str(s["breaking"])),
        ("Warning", str(s["warning"])),
        ("Non-Breaking", str(s["non_breaking"])),
        ("Add", str(s["add"])),
        ("Remove", str(s["remove"])),
        ("Replace", str(s["replace"])),
    ]
    m_html = "".join(
        f'<div class="metric"><div class="metric-val">{_esc(v)}</div><div class="metric-lbl">{_esc(k)}</div></div>'
        for k, v in metrics
    )
    bar = _svg_stacked_bar(
        [
            ("Breaking", s["breaking"], "#ef4444"),
            ("Warning", s["warning"], "#f59e0b"),
            ("Non-Breaking", s["non_breaking"], "#22c55e"),
        ]
    )
    filters = (
        '<div class="filter-bar">'
        '<button class="pill active" data-filter="ALL">All</button>'
        '<button class="pill" data-filter="BREAKING">Breaking</button>'
        '<button class="pill" data-filter="WARNING">Warning</button>'
        '<button class="pill" data-filter="NON_BREAKING">Non-Breaking</button>'
        '</div>'
    )
    rows = []
    for ch in report.changes:
        rows.append(
            f'<tr data-status="{_esc(ch.severity)}" data-searchable="1">'
            f'<td><span class="badge b-{_esc(ch.severity)}">{_esc(ch.severity)}</span></td>'
            f'<td><code>{_esc(ch.op)}</code></td>'
            f'<td><code>{_esc(ch.path or "/")}</code></td>'
            f'<td><code>{_esc(ch.semantic_path)}</code></td>'
            f'<td><code>{_esc(_fmt_json_val(ch.has_old, ch.old_value, 80))}</code></td>'
            f'<td><code>{_esc(_fmt_json_val(ch.has_new, ch.new_value, 80))}</code></td>'
            f'<td>{_esc(ch.reason)}</td></tr>'
        )
    sbs = _side_by_side_table(report.old_pretty, report.new_pretty, report.old_label, report.new_label)
    table_body = "".join(rows) if rows else '<tr><td colspan="7" class="muted">No structural changes detected.</td></tr>'
    return (
        f'<div class="card"><div class="card-title">JSON Structural Diff Summary '
        f'<span class="muted">{_esc(report.old_label)} → {_esc(report.new_label)}</span></div>'
        f'<div class="metrics-grid">{m_html}</div>{bar}</div>'
        f'<div class="card"><div class="card-title">RFC 6902 Changes &amp; Breaking Classification</div>{filters}'
        f'<div class="table-scroll"><table class="data-table">'
        f'<thead><tr><th>Severity</th><th>Op</th><th>Path</th><th>Semantic Path</th><th>Old</th><th>New</th><th>Reason</th></tr></thead>'
        f'<tbody>{table_body}</tbody></table></div></div>'
        f'<div class="card"><div class="card-title">Side-by-Side Normalized JSON</div>{sbs}</div>'
    )


def _render_sql_panel(report: SqlDiffReport) -> str:
    s = report.summary()
    metrics = [
        ("Tables Old", str(s["tables_old"])),
        ("Tables New", str(s["tables_new"])),
        ("Total Changes", str(s["total"])),
        ("Breaking", str(s["breaking"])),
        ("Warning", str(s["warning"])),
        ("Non-Breaking", str(s["non_breaking"])),
    ]
    m_html = "".join(
        f'<div class="metric"><div class="metric-val">{_esc(v)}</div><div class="metric-lbl">{_esc(k)}</div></div>'
        for k, v in metrics
    )
    bar = _svg_stacked_bar(
        [
            ("Breaking", s["breaking"], "#ef4444"),
            ("Warning", s["warning"], "#f59e0b"),
            ("Non-Breaking", s["non_breaking"], "#22c55e"),
        ]
    )
    filters = (
        '<div class="filter-bar">'
        '<button class="pill active" data-filter="ALL">All</button>'
        '<button class="pill" data-filter="BREAKING">Breaking</button>'
        '<button class="pill" data-filter="WARNING">Warning</button>'
        '<button class="pill" data-filter="NON_BREAKING">Non-Breaking</button>'
        '</div>'
    )
    rows = []
    for ch in report.changes:
        target = f"{ch.table}.{ch.column}" if ch.column else ch.table
        rows.append(
            f'<tr data-status="{_esc(ch.severity)}" data-searchable="1">'
            f'<td><span class="badge b-{_esc(ch.severity)}">{_esc(ch.severity)}</span></td>'
            f'<td><code>{_esc(ch.kind)}</code></td>'
            f'<td><code>{_esc(target)}</code></td>'
            f'<td><code>{_esc(ch.old_value or "—")}</code></td>'
            f'<td><code>{_esc(ch.new_value or "—")}</code></td>'
            f'<td>{_esc(ch.hint)}</td></tr>'
        )
    table_body = "".join(rows) if rows else '<tr><td colspan="6" class="muted">No schema changes detected.</td></tr>'
    sbs = _side_by_side_table(report.old_sql, report.new_sql, report.old_label, report.new_label)
    return (
        f'<div class="card"><div class="card-title">SQL DDL Schema Diff Summary '
        f'<span class="muted">{_esc(report.old_label)} → {_esc(report.new_label)}</span></div>'
        f'<div class="metrics-grid">{m_html}</div>{bar}</div>'
        f'<div class="card"><div class="card-title">Schema Changes &amp; Safe Migration Hints</div>{filters}'
        f'<div class="table-scroll"><table class="data-table">'
        f'<thead><tr><th>Severity</th><th>Kind</th><th>Target</th><th>Old</th><th>New</th><th>Hint</th></tr></thead>'
        f'<tbody>{table_body}</tbody></table></div></div>'
        f'<div class="card"><div class="card-title">Generated Safe Migration SQL</div>'
        f'<pre class="code-box">{_esc(report.migration_script())}</pre></div>'
        f'<div class="card"><div class="card-title">Side-by-Side DDL</div>{sbs}</div>'
    )


def _wrap_html(title: str, subtitle: str, body_html: str) -> str:
    return (
        '<!DOCTYPE html>\n'
        '<html lang="zh-CN" data-theme="dark">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(title)}</title>\n"
        f"<style>{_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<header class="topbar">'
        '<div class="brand">'
        '<svg width="26" height="26" viewBox="0 0 28 28" aria-hidden="true">'
        '<rect x="1" y="1" width="26" height="26" rx="7" fill="var(--accent)" opacity="0.18"/>'
        '<path d="M8 9h5M8 14h12M8 19h8M19 7l2 2-2 2" stroke="var(--accent)" stroke-width="2" fill="none" stroke-linecap="round"/>'
        "</svg>"
        f'<div><div class="brand-title">{_esc(title)}</div><div class="brand-sub">{_esc(subtitle)}</div></div>'
        "</div>"
        '<div class="controls">'
        '<input id="global-search" class="search" type="search" placeholder="Search path, heading, SQL...">'
        '<button id="collapse-toggle" class="btn" type="button">Collapse Unchanged</button>'
        '<button id="expand-all" class="btn" type="button">Expand All</button>'
        '<button id="collapse-all" class="btn" type="button">Collapse All</button>'
        '<button id="theme-toggle" class="btn" type="button">Light Theme</button>'
        "</div>"
        "</header>\n"
        f'<main class="container">{body_html}'
        '<div class="footer-note">structured-diff-surgeon · pure Python 3.10+ stdlib · zero-CDN offline HTML viewer · MIT 2026 苏炜炜</div>'
        "</main>\n"
        f"<script>{_JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def render_clean_html(report: CleanReport, title: str = "Document Cleanup Viewer") -> str:
    return _wrap_html(title, "Noise & boilerplate stripping report", _render_clean_panel(report))


def render_md_diff_html(report: MdDiffReport, title: str = "Markdown Semantic Diff Viewer") -> str:
    return _wrap_html(title, f"{report.old_label} → {report.new_label}", _render_md_panel(report))


def render_json_diff_html(report: JsonDiffReport, title: str = "JSON Structural Diff Viewer") -> str:
    return _wrap_html(title, f"{report.old_label} → {report.new_label}", _render_json_panel(report))


def render_sql_diff_html(report: SqlDiffReport, title: str = "SQL DDL Diff Viewer") -> str:
    return _wrap_html(title, f"{report.old_label} → {report.new_label}", _render_sql_panel(report))


def render_combined_html(
    *,
    clean_report: CleanReport | None = None,
    md_report: MdDiffReport | None = None,
    json_report: JsonDiffReport | None = None,
    sql_report: SqlDiffReport | None = None,
    title: str = "structured-diff-surgeon Interactive Viewer",
) -> str:
    tabs: list[tuple[str, str, str]] = []
    if clean_report is not None:
        tabs.append(("tab-clean", "1. Cleanup", _render_clean_panel(clean_report)))
    if md_report is not None:
        tabs.append(("tab-md", "2. Markdown Diff", _render_md_panel(md_report)))
    if json_report is not None:
        tabs.append(("tab-json", "3. JSON Diff", _render_json_panel(json_report)))
    if sql_report is not None:
        tabs.append(("tab-sql", "4. SQL DDL Diff", _render_sql_panel(sql_report)))

    tab_btns = "".join(
        f'<button class="pill{" active" if idx == 0 else ""}" data-tab-target="{tid}" type="button">{_esc(label)}</button>'
        for idx, (tid, label, _) in enumerate(tabs)
    )
    panels = "".join(
        f'<section id="{tid}" class="tab-panel{" active" if idx == 0 else ""}">{content}</section>'
        for idx, (tid, _, content) in enumerate(tabs)
    )
    body = f'<nav class="tabs" aria-label="Report tabs">{tab_btns}</nav>{panels}'
    return _wrap_html(title, "超长文档清洗 · Markdown 语义 Diff · JSON RFC 6902 · SQL DDL 迁移外科医生", body)
