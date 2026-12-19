"""Markdown heading-tree, code-block, and table-aware semantic diff."""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from .cleaners import CleanConfig, CleanReport, clean_document

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})([^`~]*)$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_WS_RE = re.compile(r"\s+")


def _normalize_text(text: str) -> str:
    return _WS_RE.sub(" ", text.strip().lower())


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]


def _slugify(title: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff\- ]+", "", title.strip().lower())
    slug = re.sub(r"[\s]+", "-", slug).strip("-")
    return slug or "section"


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown table row on unescaped pipes."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in s:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if escaped:
        buf.append("\\")
    cells.append("".join(buf).strip())
    return cells


def _is_table_separator(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _split_table_row(line)
    return len(cells) >= 1 and all(bool(_TABLE_SEP_CELL_RE.match(c.strip())) for c in cells)


@dataclass
class MdTable:
    """Parsed Markdown table."""

    headers: list[str]
    rows: list[list[str]]
    raw: str
    start_line: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "headers": list(self.headers),
            "rows": [list(r) for r in self.rows],
            "start_line": self.start_line,
        }


@dataclass
class MdCodeBlock:
    """Parsed fenced Markdown code block preserving original fences."""

    language: str
    fence: str
    content: str
    raw: str
    start_line: int


@dataclass
class MdSection:
    """Section in a parsed Markdown heading tree."""

    order: int
    level: int
    title: str
    path: tuple[str, ...]
    raw_heading: str
    body_lines: list[str]
    start_line: int
    end_line: int
    slug: str = ""
    prose_lines: list[str] = field(default_factory=list)
    tables: list[MdTable] = field(default_factory=list)
    code_blocks: list[MdCodeBlock] = field(default_factory=list)

    @property
    def path_str(self) -> str:
        return " > ".join(self.path) if self.path else "(preamble)"

    @property
    def parent_path(self) -> tuple[str, ...]:
        return self.path[:-1]

    @property
    def body_text(self) -> str:
        return "\n".join(self.body_lines).strip()

    @property
    def full_text(self) -> str:
        if self.raw_heading:
            return f"{self.raw_heading}\n{self.body_text}".strip()
        return self.body_text

    @property
    def body_hash(self) -> str:
        norm = "\n".join(line.rstrip() for line in self.body_lines).strip()
        return _hash_text(norm)


@dataclass
class TableCellChange:
    """Single changed cell within a matched Markdown table."""

    row_key: str
    column: str
    old_value: str
    new_value: str
    row_index_old: int
    row_index_new: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_key": self.row_key,
            "column": self.column,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "row_index_old": self.row_index_old,
            "row_index_new": self.row_index_new,
        }


@dataclass
class TableDiff:
    """Cell-level diff between two matched Markdown tables."""

    status: str  # "UNCHANGED" | "MODIFIED" | "ADDED" | "REMOVED"
    headers_old: list[str]
    headers_new: list[str]
    added_columns: list[str] = field(default_factory=list)
    removed_columns: list[str] = field(default_factory=list)
    cell_changes: list[TableCellChange] = field(default_factory=list)
    added_rows: list[list[str]] = field(default_factory=list)
    removed_rows: list[list[str]] = field(default_factory=list)
    keyed_by: str | None = None
    table_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "table_index": self.table_index,
            "headers_old": list(self.headers_old),
            "headers_new": list(self.headers_new),
            "added_columns": list(self.added_columns),
            "removed_columns": list(self.removed_columns),
            "keyed_by": self.keyed_by,
            "cell_changes": [c.to_dict() for c in self.cell_changes],
            "added_rows": [list(r) for r in self.added_rows],
            "removed_rows": [list(r) for r in self.removed_rows],
        }


@dataclass
class CodeBlockDiff:
    """Diff between two fenced code blocks with fences preserved."""

    status: str  # "UNCHANGED" | "MODIFIED" | "ADDED" | "REMOVED"
    language: str
    old_block: str = ""
    new_block: str = ""
    diff_lines: list[str] = field(default_factory=list)
    block_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "block_index": self.block_index,
            "language": self.language,
            "old_block": self.old_block,
            "new_block": self.new_block,
            "diff_lines": list(self.diff_lines),
        }


@dataclass
class ProseDiffLine:
    """Single line entry in a prose diff."""

    tag: str  # "equal" | "add" | "remove"
    old_line: str | None
    new_line: str | None


@dataclass
class SectionDiff:
    """Semantic diff entry for a Markdown section."""

    status: str  # "UNCHANGED" | "MODIFIED" | "MOVED" | "MOVED_MODIFIED" | "ADDED" | "REMOVED"
    title: str
    path_old: str | None
    path_new: str | None
    order_old: int | None
    order_new: int | None
    level_old: int | None
    level_new: int | None
    is_moved: bool = False
    renamed_from: str | None = None
    prose_diff: list[ProseDiffLine] = field(default_factory=list)
    table_diffs: list[TableDiff] = field(default_factory=list)
    code_diffs: list[CodeBlockDiff] = field(default_factory=list)
    old_text: str = ""
    new_text: str = ""

    @property
    def has_content_changes(self) -> bool:
        prose_changed = any(d.tag != "equal" for d in self.prose_diff)
        tables_changed = any(t.status != "UNCHANGED" for t in self.table_diffs)
        code_changed = any(c.status != "UNCHANGED" for c in self.code_diffs)
        return prose_changed or tables_changed or code_changed or bool(self.renamed_from)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "title": self.title,
            "path_old": self.path_old,
            "path_new": self.path_new,
            "order_old": self.order_old,
            "order_new": self.order_new,
            "level_old": self.level_old,
            "level_new": self.level_new,
            "is_moved": self.is_moved,
            "renamed_from": self.renamed_from,
            "prose_changes": sum(1 for d in self.prose_diff if d.tag != "equal"),
            "prose_diff": [
                {"tag": d.tag, "old_line": d.old_line, "new_line": d.new_line}
                for d in self.prose_diff
            ],
            "table_diffs": [t.to_dict() for t in self.table_diffs],
            "code_diffs": [c.to_dict() for c in self.code_diffs],
        }


@dataclass
class MdDiffReport:
    """Complete semantic diff report for two Markdown documents."""

    sections: list[SectionDiff]
    old_label: str = "old.md"
    new_label: str = "new.md"
    old_text: str = ""
    new_text: str = ""
    clean_old: CleanReport | None = None
    clean_new: CleanReport | None = None

    def summary(self) -> dict[str, int]:
        return {
            "total_sections": len(self.sections),
            "unchanged": sum(1 for s in self.sections if s.status == "UNCHANGED"),
            "modified": sum(1 for s in self.sections if s.status in ("MODIFIED", "MOVED_MODIFIED")),
            "moved": sum(1 for s in self.sections if s.is_moved),
            "added": sum(1 for s in self.sections if s.status == "ADDED"),
            "removed": sum(1 for s in self.sections if s.status == "REMOVED"),
            "table_cell_changes": sum(
                len(td.cell_changes) for s in self.sections for td in s.table_diffs
            ),
            "code_blocks_changed": sum(
                1 for s in self.sections for cd in s.code_diffs if cd.status != "UNCHANGED"
            ),
        }

    @property
    def has_changes(self) -> bool:
        return any(s.status != "UNCHANGED" for s in self.sections)

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_label": self.old_label,
            "new_label": self.new_label,
            "summary": self.summary(),
            "sections": [s.to_dict() for s in self.sections],
            "clean_old": self.clean_old.to_dict() if self.clean_old else None,
            "clean_new": self.clean_new.to_dict() if self.clean_new else None,
        }


def _parse_section_blocks(
    body_lines: list[str],
    base_line: int,
) -> tuple[list[str], list[MdTable], list[MdCodeBlock]]:
    """Extract prose lines, Markdown tables, and fenced code blocks from section body."""
    prose: list[str] = []
    tables: list[MdTable] = []
    code_blocks: list[MdCodeBlock] = []

    i = 0
    n = len(body_lines)
    while i < n:
        line = body_lines[i]
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            fence = fence_match.group(1)
            fence_char = fence[0]
            fence_len = len(fence)
            lang = fence_match.group(2).strip().split()[0] if fence_match.group(2).strip() else ""
            start = i
            raw_lines = [line]
            content_lines: list[str] = []
            i += 1
            while i < n:
                raw_lines.append(body_lines[i])
                close_m = _FENCE_RE.match(body_lines[i])
                if (
                    close_m
                    and close_m.group(1)[0] == fence_char
                    and len(close_m.group(1)) >= fence_len
                    and not close_m.group(2).strip()
                ):
                    i += 1
                    break
                content_lines.append(body_lines[i])
                i += 1
            code_blocks.append(
                MdCodeBlock(
                    language=lang,
                    fence=fence,
                    content="\n".join(content_lines),
                    raw="\n".join(raw_lines),
                    start_line=base_line + start,
                )
            )
            continue

        if (
            "|" in line
            and i + 1 < n
            and _is_table_separator(body_lines[i + 1])
        ):
            start = i
            headers = _split_table_row(line)
            raw_tbl = [line, body_lines[i + 1]]
            rows: list[list[str]] = []
            i += 2
            while i < n and body_lines[i].strip() and "|" in body_lines[i] and not _FENCE_RE.match(body_lines[i]):
                row = _split_table_row(body_lines[i])
                # Pad/trim row length to match header column count for clean cell comparison.
                if len(row) < len(headers):
                    row.extend([""] * (len(headers) - len(row)))
                rows.append(row)
                raw_tbl.append(body_lines[i])
                i += 1
            tables.append(
                MdTable(
                    headers=headers,
                    rows=rows,
                    raw="\n".join(raw_tbl),
                    start_line=base_line + start,
                )
            )
            continue

        prose.append(line)
        i += 1

    # Trim leading/trailing empty prose lines.
    while prose and not prose[0].strip():
        prose.pop(0)
    while prose and not prose[-1].strip():
        prose.pop()

    return prose, tables, code_blocks


def parse_markdown_sections(text: str) -> list[MdSection]:
    """Parse Markdown text into ordered heading-tree sections (ignoring '#' inside code fences)."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    sections: list[MdSection] = []

    heading_stack: list[tuple[int, str]] = []
    current_heading = ""
    current_level = 0
    current_title = "(preamble)"
    current_path: tuple[str, ...] = ()
    current_start = 1
    current_body: list[str] = []
    has_content = False

    fence_char = ""
    fence_len = 0

    def flush(end_line: int) -> None:
        nonlocal current_body
        if not current_heading and not any(ln.strip() for ln in current_body):
            return
        body_start = current_start + (1 if current_heading else 0)
        prose, tables, code_blocks = _parse_section_blocks(current_body, body_start)
        sections.append(
            MdSection(
                order=len(sections),
                level=current_level,
                title=current_title,
                path=current_path,
                raw_heading=current_heading,
                body_lines=list(current_body),
                start_line=current_start,
                end_line=max(current_start, end_line),
                slug=_slugify(current_title),
                prose_lines=prose,
                tables=tables,
                code_blocks=code_blocks,
            )
        )

    for idx, line in enumerate(lines):
        line_no = idx + 1
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
            elif (
                marker[0] == fence_char
                and len(marker) >= fence_len
                and not fence_match.group(2).strip()
            ):
                fence_char = ""
                fence_len = 0
            current_body.append(line)
            has_content = True
            continue

        if not fence_char:
            h_match = _HEADING_RE.match(line)
            if h_match:
                if has_content or current_heading:
                    flush(line_no - 1)
                level = len(h_match.group(1))
                title = h_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                current_heading = line.rstrip()
                current_level = level
                current_title = title
                current_path = tuple(t for _, t in heading_stack)
                current_start = line_no
                current_body = []
                has_content = True
                continue

        if line.strip():
            has_content = True
        current_body.append(line)

    flush(len(lines))
    return sections


def _lis_positions(values: list[int]) -> set[int]:
    """Return positions belonging to a Longest Increasing Subsequence of ``values``."""
    if not values:
        return set()
    n = len(values)
    dp = [1] * n
    prev = [-1] * n
    for i in range(n):
        for j in range(i):
            if values[j] < values[i] and dp[j] + 1 > dp[i]:
                dp[i] = dp[j] + 1
                prev[i] = j
    best_idx = max(range(n), key=lambda i: dp[i])
    lis_indices: set[int] = set()
    while best_idx != -1:
        lis_indices.add(best_idx)
        best_idx = prev[best_idx]
    return lis_indices


def _diff_prose(old_lines: list[str], new_lines: list[str]) -> list[ProseDiffLine]:
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    out: list[ProseDiffLine] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for ol, nl in zip(old_lines[i1:i2], new_lines[j1:j2]):
                out.append(ProseDiffLine(tag="equal", old_line=ol, new_line=nl))
        elif tag == "delete":
            for ol in old_lines[i1:i2]:
                out.append(ProseDiffLine(tag="remove", old_line=ol, new_line=None))
        elif tag == "insert":
            for nl in new_lines[j1:j2]:
                out.append(ProseDiffLine(tag="add", old_line=None, new_line=nl))
        else:
            old_chunk = old_lines[i1:i2]
            new_chunk = new_lines[j1:j2]
            common = min(len(old_chunk), len(new_chunk))
            for k in range(common):
                out.append(ProseDiffLine(tag="remove", old_line=old_chunk[k], new_line=None))
                out.append(ProseDiffLine(tag="add", old_line=None, new_line=new_chunk[k]))
            for ol in old_chunk[common:]:
                out.append(ProseDiffLine(tag="remove", old_line=ol, new_line=None))
            for nl in new_chunk[common:]:
                out.append(ProseDiffLine(tag="add", old_line=None, new_line=nl))
    return out


def _diff_single_table(old_tbl: MdTable, new_tbl: MdTable, index: int) -> TableDiff:
    if old_tbl.headers == new_tbl.headers and old_tbl.rows == new_tbl.rows:
        return TableDiff(
            status="UNCHANGED",
            headers_old=list(old_tbl.headers),
            headers_new=list(new_tbl.headers),
            table_index=index,
        )

    old_hdr_norm = [_normalize_text(h) for h in old_tbl.headers]
    new_hdr_norm = [_normalize_text(h) for h in new_tbl.headers]
    old_col_map = {h: i for i, h in enumerate(old_hdr_norm)}
    new_col_map = {h: i for i, h in enumerate(new_hdr_norm)}

    added_cols = [h for h in new_tbl.headers if _normalize_text(h) not in old_col_map]
    removed_cols = [h for h in old_tbl.headers if _normalize_text(h) not in new_col_map]
    common_cols = [
        (h, old_col_map[_normalize_text(h)], new_col_map[_normalize_text(h)])
        for h in new_tbl.headers
        if _normalize_text(h) in old_col_map
    ]

    # Key rows by first column if all values are non-empty and unique in both tables.
    old_keys = [_normalize_text(r[0]) if r else "" for r in old_tbl.rows]
    new_keys = [_normalize_text(r[0]) if r else "" for r in new_tbl.rows]
    can_key_by_col0 = (
        bool(old_tbl.headers)
        and bool(new_tbl.headers)
        and _normalize_text(old_tbl.headers[0]) == _normalize_text(new_tbl.headers[0])
        and all(k for k in old_keys)
        and all(k for k in new_keys)
        and len(set(old_keys)) == len(old_keys)
        and len(set(new_keys)) == len(new_keys)
    )

    cell_changes: list[TableCellChange] = []
    added_rows: list[list[str]] = []
    removed_rows: list[list[str]] = []

    if can_key_by_col0:
        old_row_map = {k: (idx, row) for idx, (k, row) in enumerate(zip(old_keys, old_tbl.rows))}
        new_row_map = {k: (idx, row) for idx, (k, row) in enumerate(zip(new_keys, new_tbl.rows))}
        for k, (oi, orow) in old_row_map.items():
            if k not in new_row_map:
                removed_rows.append(list(orow))
                continue
            ni, nrow = new_row_map[k]
            row_label = nrow[0] if nrow else f"row {ni + 1}"
            for col_name, o_ci, n_ci in common_cols:
                ov = orow[o_ci] if o_ci < len(orow) else ""
                nv = nrow[n_ci] if n_ci < len(nrow) else ""
                if ov != nv:
                    cell_changes.append(
                        TableCellChange(
                            row_key=row_label,
                            column=col_name,
                            old_value=ov,
                            new_value=nv,
                            row_index_old=oi,
                            row_index_new=ni,
                        )
                    )
        for k, (_, nrow) in new_row_map.items():
            if k not in old_row_map:
                added_rows.append(list(nrow))
        keyed_by = old_tbl.headers[0]
    else:
        min_rows = min(len(old_tbl.rows), len(new_tbl.rows))
        for r_idx in range(min_rows):
            orow = old_tbl.rows[r_idx]
            nrow = new_tbl.rows[r_idx]
            for col_name, o_ci, n_ci in common_cols:
                ov = orow[o_ci] if o_ci < len(orow) else ""
                nv = nrow[n_ci] if n_ci < len(nrow) else ""
                if ov != nv:
                    cell_changes.append(
                        TableCellChange(
                            row_key=f"row {r_idx + 1}",
                            column=col_name,
                            old_value=ov,
                            new_value=nv,
                            row_index_old=r_idx,
                            row_index_new=r_idx,
                        )
                    )
        if len(new_tbl.rows) > min_rows:
            added_rows.extend([list(r) for r in new_tbl.rows[min_rows:]])
        if len(old_tbl.rows) > min_rows:
            removed_rows.extend([list(r) for r in old_tbl.rows[min_rows:]])
        keyed_by = None

    changed = bool(added_cols or removed_cols or cell_changes or added_rows or removed_rows)
    return TableDiff(
        status="MODIFIED" if changed else "UNCHANGED",
        headers_old=list(old_tbl.headers),
        headers_new=list(new_tbl.headers),
        added_columns=added_cols,
        removed_columns=removed_cols,
        cell_changes=cell_changes,
        added_rows=added_rows,
        removed_rows=removed_rows,
        keyed_by=keyed_by,
        table_index=index,
    )


def _diff_tables(old_tables: list[MdTable], new_tables: list[MdTable]) -> list[TableDiff]:
    diffs: list[TableDiff] = []
    used_new: set[int] = set()
    for oi, ot in enumerate(old_tables):
        best_j: int | None = None
        best_score = -1.0
        ot_hdrs = {_normalize_text(h) for h in ot.headers}
        for nj, nt in enumerate(new_tables):
            if nj in used_new:
                continue
            nt_hdrs = {_normalize_text(h) for h in nt.headers}
            union = ot_hdrs | nt_hdrs
            score = len(ot_hdrs & nt_hdrs) / len(union) if union else 0.0
            if score > best_score:
                best_score = score
                best_j = nj
        if best_j is not None and best_score >= 0.34:
            used_new.add(best_j)
            diffs.append(_diff_single_table(ot, new_tables[best_j], len(diffs)))
        else:
            diffs.append(
                TableDiff(
                    status="REMOVED",
                    headers_old=list(ot.headers),
                    headers_new=[],
                    removed_rows=[list(r) for r in ot.rows],
                    table_index=len(diffs),
                )
            )
    for nj, nt in enumerate(new_tables):
        if nj not in used_new:
            diffs.append(
                TableDiff(
                    status="ADDED",
                    headers_old=[],
                    headers_new=list(nt.headers),
                    added_rows=[list(r) for r in nt.rows],
                    table_index=len(diffs),
                )
            )
    return diffs


def _diff_code_blocks(old_blocks: list[MdCodeBlock], new_blocks: list[MdCodeBlock]) -> list[CodeBlockDiff]:
    diffs: list[CodeBlockDiff] = []
    used_new: set[int] = set()

    for oi, ob in enumerate(old_blocks):
        match_idx: int | None = None
        # First prefer exact content & language match.
        for nj, nb in enumerate(new_blocks):
            if nj not in used_new and nb.language.lower() == ob.language.lower() and nb.content == ob.content:
                match_idx = nj
                break
        # Next prefer same language with best similarity.
        if match_idx is None:
            best_sim = -1.0
            for nj, nb in enumerate(new_blocks):
                if nj in used_new or nb.language.lower() != ob.language.lower():
                    continue
                sim = difflib.SequenceMatcher(a=ob.content, b=nb.content).ratio()
                if sim > best_sim:
                    best_sim = sim
                    match_idx = nj
        if match_idx is None:
            diffs.append(
                CodeBlockDiff(
                    status="REMOVED",
                    language=ob.language,
                    old_block=ob.raw,
                    diff_lines=[f"-{ln}" for ln in ob.raw.splitlines()],
                    block_index=len(diffs),
                )
            )
            continue

        used_new.add(match_idx)
        nb = new_blocks[match_idx]
        if ob.raw == nb.raw:
            diffs.append(
                CodeBlockDiff(
                    status="UNCHANGED",
                    language=nb.language or ob.language,
                    old_block=ob.raw,
                    new_block=nb.raw,
                    block_index=len(diffs),
                )
            )
        else:
            # Compute unified diff preserving opening & closing fences.
            u_diff = list(
                difflib.unified_diff(
                    ob.raw.splitlines(),
                    nb.raw.splitlines(),
                    fromfile=f"old ({ob.language or 'text'})",
                    tofile=f"new ({nb.language or 'text'})",
                    lineterm="",
                )
            )
            diffs.append(
                CodeBlockDiff(
                    status="MODIFIED",
                    language=nb.language or ob.language,
                    old_block=ob.raw,
                    new_block=nb.raw,
                    diff_lines=u_diff,
                    block_index=len(diffs),
                )
            )

    for nj, nb in enumerate(new_blocks):
        if nj not in used_new:
            diffs.append(
                CodeBlockDiff(
                    status="ADDED",
                    language=nb.language,
                    new_block=nb.raw,
                    diff_lines=[f"+{ln}" for ln in nb.raw.splitlines()],
                    block_index=len(diffs),
                )
            )
    return diffs


def _section_similarity(a: MdSection, b: MdSection) -> float:
    title_sim = difflib.SequenceMatcher(
        a=_normalize_text(a.title), b=_normalize_text(b.title)
    ).ratio()
    body_sim = difflib.SequenceMatcher(a=a.body_text, b=b.body_text).ratio()
    if not a.body_text and not b.body_text:
        return title_sim
    return 0.35 * title_sim + 0.65 * body_sim


def diff_markdown(
    old_text: str,
    new_text: str,
    *,
    old_label: str = "old.md",
    new_label: str = "new.md",
    pre_clean: bool = False,
    clean_config: CleanConfig | None = None,
) -> MdDiffReport:
    """Compute a heading-tree, code-block, and table-aware semantic diff."""
    clean_old: CleanReport | None = None
    clean_new: CleanReport | None = None
    if pre_clean:
        clean_old = clean_document(old_text, clean_config)
        clean_new = clean_document(new_text, clean_config)
        old_work = clean_old.cleaned_text
        new_work = clean_new.cleaned_text
    else:
        old_work = old_text.replace("\r\n", "\n").replace("\r", "\n")
        new_work = new_text.replace("\r\n", "\n").replace("\r", "\n")

    old_sections = parse_markdown_sections(old_work)
    new_sections = parse_markdown_sections(new_work)

    # Match old_idx -> new_idx across three deterministic passes.
    matches: dict[int, int] = {}
    used_old: set[int] = set()
    used_new: set[int] = set()
    renamed_pairs: set[tuple[int, int]] = set()

    # Pass 1: exact normalized title + body hash match (handles moved identical sections cleanly).
    new_by_title_hash: dict[tuple[str, str], list[int]] = {}
    for ns in new_sections:
        key = (_normalize_text(ns.title), ns.body_hash)
        new_by_title_hash.setdefault(key, []).append(ns.order)
    for os in old_sections:
        key = (_normalize_text(os.title), os.body_hash)
        candidates = [nj for nj in new_by_title_hash.get(key, []) if nj not in used_new]
        if candidates:
            nj = candidates[0]
            matches[os.order] = nj
            used_old.add(os.order)
            used_new.add(nj)

    # Pass 2: exact normalized title match (prefer same parent path, then highest body similarity).
    for os in old_sections:
        if os.order in used_old:
            continue
        t_norm = _normalize_text(os.title)
        cands = [
            ns
            for ns in new_sections
            if ns.order not in used_new and _normalize_text(ns.title) == t_norm
        ]
        if not cands:
            continue
        best = max(
            cands,
            key=lambda ns: (
                1 if ns.parent_path == os.parent_path else 0,
                difflib.SequenceMatcher(a=os.body_text, b=ns.body_text).ratio(),
            ),
        )
        matches[os.order] = best.order
        used_old.add(os.order)
        used_new.add(best.order)

    # Pass 3: fuzzy body/title similarity match for renamed or moved-and-retitled sections.
    pair_scores: list[tuple[float, int, int]] = []
    for os in old_sections:
        if os.order in used_old:
            continue
        for ns in new_sections:
            if ns.order in used_new:
                continue
            sim = _section_similarity(os, ns)
            if sim >= 0.62:
                pair_scores.append((sim, os.order, ns.order))
    for _, oi, nj in sorted(pair_scores, reverse=True):
        if oi in used_old or nj in used_new:
            continue
        matches[oi] = nj
        used_old.add(oi)
        used_new.add(nj)
        if _normalize_text(old_sections[oi].title) != _normalize_text(new_sections[nj].title):
            renamed_pairs.add((oi, nj))

    # Determine truly moved sections via Longest Increasing Subsequence of old indices in new order.
    matched_by_new = sorted(((nj, oi) for oi, nj in matches.items()), key=lambda x: x[0])
    old_order_seq = [oi for _, oi in matched_by_new]
    lis_pos = _lis_positions(old_order_seq)
    moved_pairs: set[tuple[int, int]] = set()
    for pos, (nj, oi) in enumerate(matched_by_new):
        os = old_sections[oi]
        ns = new_sections[nj]
        if pos not in lis_pos or os.parent_path != ns.parent_path:
            moved_pairs.add((oi, nj))

    # Emit ordered section diffs walking new document order, inserting removed sections inline.
    section_diffs: list[SectionDiff] = []
    inv_matches = {nj: oi for oi, nj in matches.items()}
    emitted_removed: set[int] = set()

    def emit_removed(oi: int) -> None:
        if oi in emitted_removed:
            return
        emitted_removed.add(oi)
        os = old_sections[oi]
        section_diffs.append(
            SectionDiff(
                status="REMOVED",
                title=os.title,
                path_old=os.path_str,
                path_new=None,
                order_old=os.order,
                order_new=None,
                level_old=os.level,
                level_new=None,
                prose_diff=[ProseDiffLine("remove", ln, None) for ln in os.prose_lines],
                table_diffs=[
                    TableDiff(
                        status="REMOVED",
                        headers_old=list(t.headers),
                        headers_new=[],
                        removed_rows=[list(r) for r in t.rows],
                        table_index=idx,
                    )
                    for idx, t in enumerate(os.tables)
                ],
                code_diffs=[
                    CodeBlockDiff(
                        status="REMOVED",
                        language=cb.language,
                        old_block=cb.raw,
                        diff_lines=[f"-{ln}" for ln in cb.raw.splitlines()],
                        block_index=idx,
                    )
                    for idx, cb in enumerate(os.code_blocks)
                ],
                old_text=os.full_text,
                new_text="",
            )
        )

    for ns in new_sections:
        if ns.order not in inv_matches:
            section_diffs.append(
                SectionDiff(
                    status="ADDED",
                    title=ns.title,
                    path_old=None,
                    path_new=ns.path_str,
                    order_old=None,
                    order_new=ns.order,
                    level_old=None,
                    level_new=ns.level,
                    prose_diff=[ProseDiffLine("add", None, ln) for ln in ns.prose_lines],
                    table_diffs=[
                        TableDiff(
                            status="ADDED",
                            headers_old=[],
                            headers_new=list(t.headers),
                            added_rows=[list(r) for r in t.rows],
                            table_index=idx,
                        )
                        for idx, t in enumerate(ns.tables)
                    ],
                    code_diffs=[
                        CodeBlockDiff(
                            status="ADDED",
                            language=cb.language,
                            new_block=cb.raw,
                            diff_lines=[f"+{ln}" for ln in cb.raw.splitlines()],
                            block_index=idx,
                        )
                        for idx, cb in enumerate(ns.code_blocks)
                    ],
                    old_text="",
                    new_text=ns.full_text,
                )
            )
            continue

        oi = inv_matches[ns.order]
        os = old_sections[oi]
        prose_diff = _diff_prose(os.prose_lines, ns.prose_lines)
        table_diffs = _diff_tables(os.tables, ns.tables)
        code_diffs = _diff_code_blocks(os.code_blocks, ns.code_blocks)
        is_moved = (oi, ns.order) in moved_pairs
        renamed_from = os.title if (oi, ns.order) in renamed_pairs else None
        content_changed = (
            any(d.tag != "equal" for d in prose_diff)
            or any(t.status != "UNCHANGED" for t in table_diffs)
            or any(c.status != "UNCHANGED" for c in code_diffs)
            or renamed_from is not None
        )

        if is_moved and content_changed:
            status = "MOVED_MODIFIED"
        elif is_moved:
            status = "MOVED"
        elif content_changed:
            status = "MODIFIED"
        else:
            status = "UNCHANGED"

        section_diffs.append(
            SectionDiff(
                status=status,
                title=ns.title,
                path_old=os.path_str,
                path_new=ns.path_str,
                order_old=os.order,
                order_new=ns.order,
                level_old=os.level,
                level_new=ns.level,
                is_moved=is_moved,
                renamed_from=renamed_from,
                prose_diff=prose_diff,
                table_diffs=table_diffs,
                code_diffs=code_diffs,
                old_text=os.full_text,
                new_text=ns.full_text,
            )
        )

    for os in old_sections:
        if os.order not in used_old:
            emit_removed(os.order)

    return MdDiffReport(
        sections=section_diffs,
        old_label=old_label,
        new_label=new_label,
        old_text=old_work,
        new_text=new_work,
        clean_old=clean_old,
        clean_new=clean_new,
    )
