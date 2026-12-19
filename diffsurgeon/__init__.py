"""structured-diff-surgeon: semantic diff & cleanup surgeon for long docs, Markdown, JSON, and SQL DDL."""

from __future__ import annotations

from .cleaners import CleanConfig, CleanReport, clean_document
from .json_diff import JsonChange, JsonDiffReport, diff_json, diff_json_files
from .md_diff import (
    CodeBlockDiff,
    MdDiffReport,
    MdSection,
    SectionDiff,
    TableCellChange,
    TableDiff,
    diff_markdown,
    parse_markdown_sections,
)
from .sql_diff import (
    ColumnDef,
    IndexDef,
    SchemaChange,
    SqlDiffReport,
    TableDef,
    diff_sql_ddl,
    parse_sql_schema,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "CleanConfig",
    "CleanReport",
    "clean_document",
    "MdSection",
    "TableCellChange",
    "TableDiff",
    "CodeBlockDiff",
    "SectionDiff",
    "MdDiffReport",
    "parse_markdown_sections",
    "diff_markdown",
    "JsonChange",
    "JsonDiffReport",
    "diff_json",
    "diff_json_files",
    "ColumnDef",
    "IndexDef",
    "TableDef",
    "SchemaChange",
    "SqlDiffReport",
    "parse_sql_schema",
    "diff_sql_ddl",
]
