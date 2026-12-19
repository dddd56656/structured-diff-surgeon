"""Pure-Python SQL DDL tokenizer, parser, schema diff, and safe migration hint generator."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Token:
    kind: str  # "IDENT" | "STRING" | "NUMBER" | "SYMBOL"
    value: str
    quoted: bool = False


def tokenize_sql(sql: str) -> list[Token]:
    """Tokenize SQL DDL while stripping line/block comments and preserving quoted strings."""
    tokens: list[Token] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        # Line comment: -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            continue
        # Hash line comment (MySQL): # ...
        if ch == "#":
            i += 1
            while i < n and sql[i] != "\n":
                i += 1
            continue
        # Block comment: /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i += 2
            continue
        # Single-quoted string literal (handles '' and \' escapes).
        if ch == "'":
            j = i + 1
            buf = ["'"]
            while j < n:
                c = sql[j]
                buf.append(c)
                if c == "'" and j + 1 < n and sql[j + 1] == "'":
                    buf.append("'")
                    j += 2
                    continue
                if c == "\\" and j + 1 < n:
                    buf.append(sql[j + 1])
                    j += 2
                    continue
                if c == "'":
                    j += 1
                    break
                j += 1
            tokens.append(Token("STRING", "".join(buf)))
            i = j
            continue
        # Quoted identifiers: "...", `...`, [...]
        if ch in ('"', "`"):
            quote = ch
            j = i + 1
            buf = []
            while j < n:
                c = sql[j]
                if c == quote:
                    if j + 1 < n and sql[j + 1] == quote:
                        buf.append(quote)
                        j += 2
                        continue
                    j += 1
                    break
                buf.append(c)
                j += 1
            tokens.append(Token("IDENT", "".join(buf), quoted=True))
            i = j
            continue
        if ch == "[":
            j = i + 1
            buf = []
            while j < n and sql[j] != "]":
                buf.append(sql[j])
                j += 1
            if j < n and sql[j] == "]":
                j += 1
            tokens.append(Token("IDENT", "".join(buf), quoted=True))
            i = j
            continue
        # Numbers (integers and decimals).
        if ch.isdigit():
            j = i
            while j < n and (sql[j].isdigit() or sql[j] == "."):
                j += 1
            tokens.append(Token("NUMBER", sql[i:j]))
            i = j
            continue
        # Unquoted identifier / keyword.
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (sql[j].isalnum() or sql[j] in ("_", "$")):
                j += 1
            tokens.append(Token("IDENT", sql[i:j], quoted=False))
            i = j
            continue
        # Two-char symbols like ::, !=, <>, <=, >=.
        if i + 1 < n and sql[i : i + 2] in ("::", "!=", "<>", "<=", ">="):
            tokens.append(Token("SYMBOL", sql[i : i + 2]))
            i += 2
            continue
        tokens.append(Token("SYMBOL", ch))
        i += 1
    return tokens


@dataclass
class ColumnDef:
    name: str
    raw_type: str
    norm_type: str
    length: int | None = None
    precision: int | None = None
    scale: int | None = None
    nullable: bool = True
    default: str | None = None
    primary_key: bool = False
    unique: bool = False
    auto_increment: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "raw_type": self.raw_type,
            "norm_type": self.norm_type,
            "length": self.length,
            "precision": self.precision,
            "scale": self.scale,
            "nullable": self.nullable,
            "default": self.default,
            "primary_key": self.primary_key,
            "unique": self.unique,
            "auto_increment": self.auto_increment,
        }


@dataclass
class IndexDef:
    name: str
    table_name: str
    columns: list[str]
    unique: bool = False


@dataclass
class TableDef:
    name: str
    columns: dict[str, ColumnDef] = field(default_factory=dict)
    primary_keys: list[str] = field(default_factory=list)
    unique_constraints: list[list[str]] = field(default_factory=list)
    indexes: dict[str, IndexDef] = field(default_factory=dict)
    raw_sql: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": {k: v.to_dict() for k, v in self.columns.items()},
            "primary_keys": list(self.primary_keys),
            "unique_constraints": [list(u) for u in self.unique_constraints],
            "indexes": {
                k: {"name": idx.name, "columns": list(idx.columns), "unique": idx.unique}
                for k, idx in self.indexes.items()
            },
        }


@dataclass
class SchemaChange:
    kind: str  # TABLE_ADDED | TABLE_DROPPED | COLUMN_ADDED | COLUMN_DROPPED | COLUMN_TYPE_CHANGED | COLUMN_NULLABILITY_CHANGED | COLUMN_DEFAULT_CHANGED | PRIMARY_KEY_CHANGED | UNIQUE_ADDED | UNIQUE_DROPPED | INDEX_ADDED | INDEX_DROPPED
    table: str
    severity: str  # "BREAKING" | "WARNING" | "NON_BREAKING"
    message: str
    column: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    migration_sql: str = ""
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "table": self.table,
            "column": self.column,
            "severity": self.severity,
            "message": self.message,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "migration_sql": self.migration_sql,
            "hint": self.hint,
        }


@dataclass
class SqlDiffReport:
    changes: list[SchemaChange]
    old_tables: dict[str, TableDef] = field(default_factory=dict)
    new_tables: dict[str, TableDef] = field(default_factory=dict)
    old_sql: str = ""
    new_sql: str = ""
    old_label: str = "old.sql"
    new_label: str = "new.sql"

    @property
    def breaking_count(self) -> int:
        return sum(1 for c in self.changes if c.severity == "BREAKING")

    @property
    def warning_count(self) -> int:
        return sum(1 for c in self.changes if c.severity == "WARNING")

    @property
    def non_breaking_count(self) -> int:
        return sum(1 for c in self.changes if c.severity == "NON_BREAKING")

    @property
    def has_breaking(self) -> bool:
        return self.breaking_count > 0

    def migration_script(self) -> str:
        """Render ordered migration SQL statements with safety warning headers."""
        if not self.changes:
            return "-- No schema changes detected.\n"
        lines = [
            "-- Generated by structured-diff-surgeon",
            f"-- Changes: {len(self.changes)} total ({self.breaking_count} BREAKING, {self.warning_count} WARNING, {self.non_breaking_count} NON_BREAKING)",
            "-- Review all [BREAKING] steps and run with expand-and-contract deployment!",
            "",
        ]
        # Order non-breaking additions first, then alterations, then drops/breaking.
        rank = {"NON_BREAKING": 0, "WARNING": 1, "BREAKING": 2}
        for ch in sorted(self.changes, key=lambda c: (rank.get(c.severity, 1), c.table, c.column or "")):
            lines.append(f"-- [{ch.severity}] {ch.kind}: {ch.message}")
            if ch.hint:
                lines.append(f"-- HINT: {ch.hint}")
            if ch.migration_sql:
                lines.append(ch.migration_sql)
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def summary(self) -> dict[str, int]:
        return {
            "total": len(self.changes),
            "breaking": self.breaking_count,
            "warning": self.warning_count,
            "non_breaking": self.non_breaking_count,
            "tables_old": len(self.old_tables),
            "tables_new": len(self.new_tables),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_label": self.old_label,
            "new_label": self.new_label,
            "summary": self.summary(),
            "changes": [c.to_dict() for c in self.changes],
            "migration_sql": self.migration_script(),
        }


def _kw(tok: Token) -> str:
    return tok.value.upper() if tok.kind == "IDENT" and not tok.quoted else ""


def _split_top_level_commas(tokens: list[Token]) -> list[list[Token]]:
    parts: list[list[Token]] = []
    cur: list[Token] = []
    depth = 0
    for tok in tokens:
        if tok.kind == "SYMBOL" and tok.value == "(":
            depth += 1
        elif tok.kind == "SYMBOL" and tok.value == ")" and depth > 0:
            depth -= 1
        if tok.kind == "SYMBOL" and tok.value == "," and depth == 0:
            if cur:
                parts.append(cur)
                cur = []
            continue
        cur.append(tok)
    if cur:
        parts.append(cur)
    return parts


def _split_statements(tokens: list[Token]) -> list[list[Token]]:
    stmts: list[list[Token]] = []
    cur: list[Token] = []
    depth = 0
    for tok in tokens:
        if tok.kind == "SYMBOL" and tok.value == "(":
            depth += 1
        elif tok.kind == "SYMBOL" and tok.value == ")" and depth > 0:
            depth -= 1
        if tok.kind == "SYMBOL" and tok.value == ";" and depth == 0:
            if cur:
                stmts.append(cur)
                cur = []
            continue
        cur.append(tok)
    if cur:
        stmts.append(cur)
    return stmts


def _format_tokens(tokens: list[Token]) -> str:
    out: list[str] = []
    for tok in tokens:
        if tok.kind == "SYMBOL" and tok.value in (",", ")", "("):
            if tok.value == "(" and out and out[-1] not in ("(", ",", "="):
                out[-1] = out[-1] + "("
            elif tok.value == ")":
                out.append(")")
            elif tok.value == ",":
                if out:
                    out[-1] = out[-1] + ","
                else:
                    out.append(",")
            else:
                out.append(tok.value)
        else:
            if out and out[-1].endswith("("):
                out[-1] = out[-1] + tok.value
            elif out and out[-1] == ")":
                out[-1] = out[-1] + " " + tok.value
            else:
                out.append(tok.value)
    text = " ".join(out)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"\(\s+", "(", text)
    return text.strip()


def _parse_qualified_name(tokens: list[Token], pos: int) -> tuple[str, int]:
    """Read table or object name like ``schema.table`` and normalize to lowercase name."""
    parts = [tokens[pos].value.lower()]
    pos += 1
    while pos + 1 < len(tokens) and tokens[pos].kind == "SYMBOL" and tokens[pos].value == ".":
        parts.append(tokens[pos + 1].value.lower())
        pos += 2
    return ".".join(parts), pos


def _extract_paren_group(tokens: list[Token], open_pos: int) -> tuple[list[Token], int]:
    """Given index of '(', return (inner_tokens, index_after_matching_close)."""
    depth = 0
    for idx in range(open_pos, len(tokens)):
        if tokens[idx].kind == "SYMBOL" and tokens[idx].value == "(":
            depth += 1
        elif tokens[idx].kind == "SYMBOL" and tokens[idx].value == ")":
            depth -= 1
            if depth == 0:
                return tokens[open_pos + 1 : idx], idx + 1
    return tokens[open_pos + 1 :], len(tokens)


def _normalize_sql_type(raw_type: str) -> tuple[str, int | None, int | None, int | None]:
    """Normalize SQL data types across Postgres/MySQL/SQLite aliases."""
    cleaned = re.sub(r"\s+", " ", raw_type.strip().lower())
    m = re.match(r"^([a-z][a-z0-9 ]*?)(?:\s*\(\s*(\d+)(?:\s*,\s*(\d+))?\s*\))?$", cleaned)
    if not m:
        return cleaned, None, None, None
    base = m.group(1).strip()
    p1 = int(m.group(2)) if m.group(2) else None
    p2 = int(m.group(3)) if m.group(3) else None

    alias_map = {
        "int": "integer",
        "int4": "integer",
        "integer": "integer",
        "signed": "integer",
        "bigint": "bigint",
        "int8": "bigint",
        "smallint": "smallint",
        "int2": "smallint",
        "tinyint": "tinyint",
        "serial": "integer",
        "bigserial": "bigint",
        "smallserial": "smallint",
        "bool": "boolean",
        "boolean": "boolean",
        "varchar": "varchar",
        "character varying": "varchar",
        "nvarchar": "varchar",
        "char": "char",
        "character": "char",
        "text": "text",
        "longtext": "text",
        "mediumtext": "text",
        "clob": "text",
        "numeric": "decimal",
        "decimal": "decimal",
        "real": "real",
        "float4": "real",
        "float": "double",
        "float8": "double",
        "double": "double",
        "double precision": "double",
        "timestamptz": "timestamptz",
        "timestamp with time zone": "timestamptz",
        "timestamp without time zone": "timestamp",
        "timestamp": "timestamp",
        "datetime": "timestamp",
        "date": "date",
        "time": "time",
        "json": "json",
        "jsonb": "jsonb",
        "uuid": "uuid",
        "bytea": "blob",
        "blob": "blob",
    }
    norm = alias_map.get(base, base)
    if norm in ("varchar", "char"):
        return norm, p1, None, None
    if norm == "decimal":
        return norm, None, p1, p2
    return norm, p1, p1, p2


_COLUMN_CONSTRAINT_KEYWORDS = {
    "NOT",
    "NULL",
    "DEFAULT",
    "PRIMARY",
    "UNIQUE",
    "CHECK",
    "REFERENCES",
    "CONSTRAINT",
    "COLLATE",
    "COMMENT",
    "AUTO_INCREMENT",
    "AUTOINCREMENT",
    "IDENTITY",
    "GENERATED",
    "ON",
}

_TABLE_CONSTRAINT_KEYWORDS = {
    "CONSTRAINT",
    "PRIMARY",
    "UNIQUE",
    "FOREIGN",
    "CHECK",
    "KEY",
    "INDEX",
    "FULLTEXT",
    "SPATIAL",
}


def _parse_column_list(tokens: list[Token]) -> list[str]:
    cols: list[str] = []
    for part in _split_top_level_commas(tokens):
        if not part:
            continue
        col_name = part[0].value.lower()
        cols.append(col_name)
    return cols


def _parse_table_item(item: list[Token], table: TableDef) -> None:
    if not item:
        return
    first_kw = _kw(item[0])

    # Table-level constraints / indexes.
    if first_kw in _TABLE_CONSTRAINT_KEYWORDS:
        idx = 0
        if first_kw == "CONSTRAINT":
            idx = 2  # skip CONSTRAINT <name>
        if idx >= len(item):
            return
        c_kw = _kw(item[idx])
        if c_kw == "PRIMARY" and idx + 1 < len(item) and _kw(item[idx + 1]) == "KEY":
            idx += 2
            if idx < len(item) and item[idx].kind == "SYMBOL" and item[idx].value == "(":
                inner, _ = _extract_paren_group(item, idx)
                table.primary_keys = _parse_column_list(inner)
        elif c_kw == "UNIQUE":
            idx += 1
            if idx < len(item) and _kw(item[idx]) in ("KEY", "INDEX"):
                idx += 1
            # Optional constraint/index name before '('.
            while idx < len(item) and not (item[idx].kind == "SYMBOL" and item[idx].value == "("):
                idx += 1
            if idx < len(item):
                inner, _ = _extract_paren_group(item, idx)
                cols = _parse_column_list(inner)
                if cols:
                    table.unique_constraints.append(cols)
        return

    # Column definition: <col_name> <type...> [constraints...]
    col_name = item[0].value.lower()
    idx = 1
    type_tokens: list[Token] = []
    while idx < len(item):
        kw = _kw(item[idx])
        if kw in _COLUMN_CONSTRAINT_KEYWORDS:
            break
        if item[idx].kind == "SYMBOL" and item[idx].value == "(":
            inner, after = _extract_paren_group(item, idx)
            type_tokens.append(item[idx])
            type_tokens.extend(inner)
            type_tokens.append(Token("SYMBOL", ")"))
            idx = after
            continue
        type_tokens.append(item[idx])
        idx += 1

    raw_type = _format_tokens(type_tokens) if type_tokens else "unknown"
    norm_type, length, precision, scale = _normalize_sql_type(raw_type)
    nullable = True
    default: str | None = None
    primary_key = False
    unique = False
    auto_inc = raw_type.strip().lower() in ("serial", "bigserial", "smallserial")

    while idx < len(item):
        kw = _kw(item[idx])
        if kw == "CONSTRAINT":
            idx += 2
            continue
        if kw == "NOT" and idx + 1 < len(item) and _kw(item[idx + 1]) == "NULL":
            nullable = False
            idx += 2
            continue
        if kw == "NULL":
            nullable = True
            idx += 1
            continue
        if kw == "PRIMARY" and idx + 1 < len(item) and _kw(item[idx + 1]) == "KEY":
            primary_key = True
            nullable = False
            idx += 2
            continue
        if kw == "UNIQUE":
            unique = True
            idx += 1
            continue
        if kw in ("AUTO_INCREMENT", "AUTOINCREMENT", "IDENTITY"):
            auto_inc = True
            idx += 1
            continue
        if kw == "DEFAULT":
            idx += 1
            def_tokens: list[Token] = []
            while idx < len(item):
                dk = _kw(item[idx])
                if dk in ("NOT", "NULL", "PRIMARY", "UNIQUE", "CHECK", "REFERENCES", "CONSTRAINT", "COLLATE", "COMMENT", "AUTO_INCREMENT", "AUTOINCREMENT", "ON"):
                    break
                if item[idx].kind == "SYMBOL" and item[idx].value == "(":
                    inner, after = _extract_paren_group(item, idx)
                    def_tokens.append(item[idx])
                    def_tokens.extend(inner)
                    def_tokens.append(Token("SYMBOL", ")"))
                    idx = after
                    continue
                def_tokens.append(item[idx])
                idx += 1
            default = _format_tokens(def_tokens) if def_tokens else None
            continue
        if kw in ("CHECK", "GENERATED") and idx + 1 < len(item):
            # Skip balanced parentheses if present.
            idx += 1
            while idx < len(item) and _kw(item[idx]) not in _COLUMN_CONSTRAINT_KEYWORDS:
                if item[idx].kind == "SYMBOL" and item[idx].value == "(":
                    _, idx = _extract_paren_group(item, idx)
                    continue
                idx += 1
            continue
        if kw in ("COLLATE", "COMMENT") and idx + 1 < len(item):
            idx += 2
            continue
        if kw == "REFERENCES":
            idx += 1
            while idx < len(item) and _kw(item[idx]) not in ("NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "CHECK", "CONSTRAINT"):
                if item[idx].kind == "SYMBOL" and item[idx].value == "(":
                    _, idx = _extract_paren_group(item, idx)
                    continue
                idx += 1
            continue
        idx += 1

    if primary_key and col_name not in table.primary_keys:
        table.primary_keys.append(col_name)
    if unique:
        table.unique_constraints.append([col_name])

    table.columns[col_name] = ColumnDef(
        name=col_name,
        raw_type=raw_type,
        norm_type=norm_type,
        length=length,
        precision=precision,
        scale=scale,
        nullable=nullable,
        default=default,
        primary_key=primary_key,
        unique=unique,
        auto_increment=auto_inc,
    )


def parse_sql_schema(sql: str) -> dict[str, TableDef]:
    """Parse ``CREATE TABLE`` and ``CREATE [UNIQUE] INDEX`` statements into table definitions."""
    tokens = tokenize_sql(sql)
    tables: dict[str, TableDef] = {}
    pending_indexes: list[IndexDef] = []

    for stmt in _split_statements(tokens):
        if len(stmt) < 3 or _kw(stmt[0]) != "CREATE":
            continue
        pos = 1
        while pos < len(stmt) and _kw(stmt[pos]) in ("TEMP", "TEMPORARY", "GLOBAL", "LOCAL", "UNLOGGED"):
            pos += 1
        if pos >= len(stmt):
            continue

        obj_kw = _kw(stmt[pos])
        if obj_kw == "TABLE":
            pos += 1
            if pos + 2 < len(stmt) and _kw(stmt[pos]) == "IF" and _kw(stmt[pos + 1]) == "NOT" and _kw(stmt[pos + 2]) == "EXISTS":
                pos += 3
            if pos >= len(stmt):
                continue
            table_name, pos = _parse_qualified_name(stmt, pos)
            if pos >= len(stmt) or not (stmt[pos].kind == "SYMBOL" and stmt[pos].value == "("):
                continue
            inner, _ = _extract_paren_group(stmt, pos)
            table = TableDef(name=table_name, raw_sql=_format_tokens(stmt) + ";")
            for item in _split_top_level_commas(inner):
                _parse_table_item(item, table)
            # Ensure primary key columns are marked non-null.
            for pk_col in table.primary_keys:
                if pk_col in table.columns:
                    table.columns[pk_col].primary_key = True
                    table.columns[pk_col].nullable = False
            tables[table_name] = table
            continue

        is_unique_idx = False
        if obj_kw == "UNIQUE":
            is_unique_idx = True
            pos += 1
            if pos >= len(stmt):
                continue
            obj_kw = _kw(stmt[pos])
        if obj_kw == "INDEX":
            pos += 1
            if pos < len(stmt) and _kw(stmt[pos]) == "CONCURRENTLY":
                pos += 1
            if pos + 2 < len(stmt) and _kw(stmt[pos]) == "IF" and _kw(stmt[pos + 1]) == "NOT" and _kw(stmt[pos + 2]) == "EXISTS":
                pos += 3
            if pos >= len(stmt):
                continue
            idx_name, pos = _parse_qualified_name(stmt, pos)
            if pos >= len(stmt) or _kw(stmt[pos]) != "ON":
                continue
            pos += 1
            if pos >= len(stmt):
                continue
            tbl_name, pos = _parse_qualified_name(stmt, pos)
            # Optional USING btree etc.
            while pos < len(stmt) and not (stmt[pos].kind == "SYMBOL" and stmt[pos].value == "("):
                pos += 1
            if pos < len(stmt):
                inner, _ = _extract_paren_group(stmt, pos)
                cols = _parse_column_list(inner)
                pending_indexes.append(
                    IndexDef(name=idx_name, table_name=tbl_name, columns=cols, unique=is_unique_idx)
                )

    for idx in pending_indexes:
        if idx.table_name in tables:
            tables[idx.table_name].indexes[idx.name] = idx
    return tables


_INT_RANK = {"tinyint": 1, "smallint": 2, "integer": 3, "bigint": 4}
_FLOAT_RANK = {"real": 1, "double": 2}


def _classify_type_change(old_col: ColumnDef, new_col: ColumnDef) -> tuple[str, str]:
    """Return (severity, description) for a column type change."""
    ot, nt = old_col.norm_type, new_col.norm_type
    if ot == nt:
        if ot in ("varchar", "char"):
            if old_col.length is not None and new_col.length is not None:
                if new_col.length < old_col.length:
                    return "BREAKING", f"Type narrowed ({old_col.raw_type} -> {new_col.raw_type}); risk of truncation"
                return "WARNING", f"Type widened ({old_col.raw_type} -> {new_col.raw_type})"
        if ot == "decimal":
            op, os_ = old_col.precision, old_col.scale or 0
            np, ns = new_col.precision, new_col.scale or 0
            if op is not None and np is not None:
                old_int_digits = op - os_
                new_int_digits = np - ns
                if new_int_digits < old_int_digits or ns < os_:
                    return "BREAKING", f"Decimal precision/scale narrowed ({old_col.raw_type} -> {new_col.raw_type})"
                return "WARNING", f"Decimal precision/scale widened ({old_col.raw_type} -> {new_col.raw_type})"
        return "NON_BREAKING", f"Type spelling normalized ({old_col.raw_type} -> {new_col.raw_type})"

    if ot in _INT_RANK and nt in _INT_RANK:
        if _INT_RANK[nt] < _INT_RANK[ot]:
            return "BREAKING", f"Integer type narrowed ({old_col.raw_type} -> {new_col.raw_type})"
        return "WARNING", f"Integer type widened ({old_col.raw_type} -> {new_col.raw_type})"

    if ot in _FLOAT_RANK and nt in _FLOAT_RANK:
        if _FLOAT_RANK[nt] < _FLOAT_RANK[ot]:
            return "BREAKING", f"Floating-point type narrowed ({old_col.raw_type} -> {new_col.raw_type})"
        return "WARNING", f"Floating-point type widened ({old_col.raw_type} -> {new_col.raw_type})"

    if ot in ("varchar", "char") and nt == "text":
        return "WARNING", f"String type widened ({old_col.raw_type} -> {new_col.raw_type})"
    if ot == "text" and nt in ("varchar", "char"):
        return "BREAKING", f"String type narrowed ({old_col.raw_type} -> {new_col.raw_type}); existing rows may exceed length"

    if ot == "json" and nt == "jsonb":
        return "WARNING", f"JSON storage changed ({old_col.raw_type} -> {new_col.raw_type}); table rewrite expected"

    return "BREAKING", f"Incompatible type change ({old_col.raw_type} -> {new_col.raw_type})"


def _column_type_equal(a: ColumnDef, b: ColumnDef) -> bool:
    if a.norm_type != b.norm_type:
        return False
    if a.norm_type in ("varchar", "char"):
        return a.length == b.length
    if a.norm_type == "decimal":
        return a.precision == b.precision and (a.scale or 0) == (b.scale or 0)
    return True


def _normalize_default(val: str | None) -> str | None:
    if val is None:
        return None
    return re.sub(r"\s+", " ", val.strip()).lower()


def _column_sql_clause(col: ColumnDef) -> str:
    parts = [col.name, col.raw_type]
    if not col.nullable:
        parts.append("NOT NULL")
    if col.default is not None:
        parts.append(f"DEFAULT {col.default}")
    return " ".join(parts)


def diff_sql_ddl(
    old_sql: str,
    new_sql: str,
    *,
    old_label: str = "old.sql",
    new_label: str = "new.sql",
) -> SqlDiffReport:
    """Compare two SQL DDL scripts and emit breaking flags plus safe migration SQL."""
    old_tables = parse_sql_schema(old_sql)
    new_tables = parse_sql_schema(new_sql)
    changes: list[SchemaChange] = []

    all_tables = sorted(set(old_tables.keys()) | set(new_tables.keys()))
    for tbl_name in all_tables:
        if tbl_name not in old_tables:
            nt = new_tables[tbl_name]
            changes.append(
                SchemaChange(
                    kind="TABLE_ADDED",
                    table=tbl_name,
                    severity="NON_BREAKING",
                    message=f"Table '{tbl_name}' added ({len(nt.columns)} columns)",
                    new_value=f"{len(nt.columns)} cols",
                    migration_sql=nt.raw_sql,
                    hint="Safe additive change; deploy table before application writes.",
                )
            )
            continue

        if tbl_name not in new_tables:
            ot = old_tables[tbl_name]
            changes.append(
                SchemaChange(
                    kind="TABLE_DROPPED",
                    table=tbl_name,
                    severity="BREAKING",
                    message=f"Table '{tbl_name}' dropped",
                    old_value=f"{len(ot.columns)} cols",
                    migration_sql=f"-- DROP TABLE {tbl_name};  -- uncomment after backup & reader removal",
                    hint="Archive/snapshot table first and confirm zero active queries before dropping.",
                )
            )
            continue

        ot = old_tables[tbl_name]
        nt = new_tables[tbl_name]
        all_cols = sorted(set(ot.columns.keys()) | set(nt.columns.keys()))

        for col_name in all_cols:
            if col_name not in ot.columns:
                nc = nt.columns[col_name]
                needs_default = not nc.nullable and nc.default is None and not nc.auto_increment
                if needs_default:
                    sev = "BREAKING"
                    hint = (
                        f"Adding NOT NULL column '{col_name}' without DEFAULT fails on populated tables. "
                        f"Use 3-step expand: add nullable -> backfill -> SET NOT NULL."
                    )
                    mig = (
                        f"ALTER TABLE {tbl_name} ADD COLUMN {col_name} {nc.raw_type};\n"
                        f"-- UPDATE {tbl_name} SET {col_name} = <backfill_value> WHERE {col_name} IS NULL;\n"
                        f"-- ALTER TABLE {tbl_name} ALTER COLUMN {col_name} SET NOT NULL;"
                    )
                else:
                    sev = "NON_BREAKING"
                    hint = "Safe additive column change."
                    mig = f"ALTER TABLE {tbl_name} ADD COLUMN {_column_sql_clause(nc)};"
                changes.append(
                    SchemaChange(
                        kind="COLUMN_ADDED",
                        table=tbl_name,
                        column=col_name,
                        severity=sev,
                        message=f"Column '{tbl_name}.{col_name}' added ({nc.raw_type}{' NOT NULL' if not nc.nullable else ''})",
                        new_value=_column_sql_clause(nc),
                        migration_sql=mig,
                        hint=hint,
                    )
                )
                continue

            if col_name not in nt.columns:
                oc = ot.columns[col_name]
                changes.append(
                    SchemaChange(
                        kind="COLUMN_DROPPED",
                        table=tbl_name,
                        column=col_name,
                        severity="BREAKING",
                        message=f"Column '{tbl_name}.{col_name}' dropped",
                        old_value=_column_sql_clause(oc),
                        migration_sql=f"-- ALTER TABLE {tbl_name} DROP COLUMN {col_name};  -- execute in contract phase",
                        hint="Stop reading/writing this column in app code before dropping it.",
                    )
                )
                continue

            oc = ot.columns[col_name]
            nc = nt.columns[col_name]

            if not _column_type_equal(oc, nc):
                sev, msg = _classify_type_change(oc, nc)
                hint = (
                    "Validate existing values fit the new type or dual-write a shadow column."
                    if sev == "BREAKING"
                    else "Verify lock duration / table rewrite impact on large tables."
                )
                changes.append(
                    SchemaChange(
                        kind="COLUMN_TYPE_CHANGED",
                        table=tbl_name,
                        column=col_name,
                        severity=sev,
                        message=f"{tbl_name}.{col_name}: {msg}",
                        old_value=oc.raw_type,
                        new_value=nc.raw_type,
                        migration_sql=f"ALTER TABLE {tbl_name} ALTER COLUMN {col_name} TYPE {nc.raw_type};",
                        hint=hint,
                    )
                )

            if oc.nullable != nc.nullable:
                if oc.nullable and not nc.nullable:
                    backfill_val = nc.default if nc.default is not None else "<backfill_value>"
                    changes.append(
                        SchemaChange(
                            kind="COLUMN_NULLABILITY_CHANGED",
                            table=tbl_name,
                            column=col_name,
                            severity="BREAKING",
                            message=f"{tbl_name}.{col_name}: nullability tightened (NULL -> NOT NULL)",
                            old_value="NULL",
                            new_value="NOT NULL",
                            migration_sql=(
                                f"UPDATE {tbl_name} SET {col_name} = {backfill_val} WHERE {col_name} IS NULL;\n"
                                f"ALTER TABLE {tbl_name} ALTER COLUMN {col_name} SET NOT NULL;"
                            ),
                            hint="Backfill NULL rows and deploy non-null app writes before tightening constraint.",
                        )
                    )
                else:
                    changes.append(
                        SchemaChange(
                            kind="COLUMN_NULLABILITY_CHANGED",
                            table=tbl_name,
                            column=col_name,
                            severity="NON_BREAKING",
                            message=f"{tbl_name}.{col_name}: nullability loosened (NOT NULL -> NULL)",
                            old_value="NOT NULL",
                            new_value="NULL",
                            migration_sql=f"ALTER TABLE {tbl_name} ALTER COLUMN {col_name} DROP NOT NULL;",
                            hint="Safe relaxation; ensure downstream consumers tolerate NULLs.",
                        )
                    )

            if _normalize_default(oc.default) != _normalize_default(nc.default):
                if nc.default is None:
                    mig = f"ALTER TABLE {tbl_name} ALTER COLUMN {col_name} DROP DEFAULT;"
                else:
                    mig = f"ALTER TABLE {tbl_name} ALTER COLUMN {col_name} SET DEFAULT {nc.default};"
                changes.append(
                    SchemaChange(
                        kind="COLUMN_DEFAULT_CHANGED",
                        table=tbl_name,
                        column=col_name,
                        severity="WARNING",
                        message=f"{tbl_name}.{col_name}: default changed ({oc.default or 'NONE'} -> {nc.default or 'NONE'})",
                        old_value=oc.default or "NONE",
                        new_value=nc.default or "NONE",
                        migration_sql=mig,
                        hint="Existing rows keep old values; new inserts without explicit value will use new default.",
                    )
                )

        if ot.primary_keys != nt.primary_keys:
            pk_sql = (
                f"ALTER TABLE {tbl_name} ADD PRIMARY KEY ({', '.join(nt.primary_keys)});"
                if nt.primary_keys
                else f"-- ALTER TABLE {tbl_name} DROP PRIMARY KEY;"
            )
            changes.append(
                SchemaChange(
                    kind="PRIMARY_KEY_CHANGED",
                    table=tbl_name,
                    severity="BREAKING",
                    message=f"{tbl_name}: primary key changed ({ot.primary_keys} -> {nt.primary_keys})",
                    old_value=", ".join(ot.primary_keys) or "NONE",
                    new_value=", ".join(nt.primary_keys) or "NONE",
                    migration_sql=f"-- Requires maintenance window / shadow table swap:\n-- {pk_sql}",
                    hint="Changing PK breaks foreign keys and replication identity; plan carefully.",
                )
            )

        old_uniques = {tuple(u) for u in ot.unique_constraints}
        new_uniques = {tuple(u) for u in nt.unique_constraints}
        for u in sorted(new_uniques - old_uniques):
            changes.append(
                SchemaChange(
                    kind="UNIQUE_ADDED",
                    table=tbl_name,
                    severity="WARNING",
                    message=f"{tbl_name}: unique constraint added on ({', '.join(u)})",
                    new_value=", ".join(u),
                    migration_sql=f"ALTER TABLE {tbl_name} ADD CONSTRAINT uq_{tbl_name}_{'_'.join(u)} UNIQUE ({', '.join(u)});",
                    hint="Check for duplicate rows before adding UNIQUE constraint.",
                )
            )
        for u in sorted(old_uniques - new_uniques):
            changes.append(
                SchemaChange(
                    kind="UNIQUE_DROPPED",
                    table=tbl_name,
                    severity="WARNING",
                    message=f"{tbl_name}: unique constraint dropped on ({', '.join(u)})",
                    old_value=", ".join(u),
                    migration_sql=f"-- ALTER TABLE {tbl_name} DROP CONSTRAINT uq_{tbl_name}_{'_'.join(u)};",
                    hint="Dropping uniqueness may allow duplicates relied on by ON CONFLICT / upserts.",
                )
            )

        all_idxs = sorted(set(ot.indexes.keys()) | set(nt.indexes.keys()))
        for idx_name in all_idxs:
            if idx_name not in ot.indexes:
                ni = nt.indexes[idx_name]
                uq = "UNIQUE " if ni.unique else ""
                changes.append(
                    SchemaChange(
                        kind="INDEX_ADDED",
                        table=tbl_name,
                        severity="NON_BREAKING",
                        message=f"{tbl_name}: index '{idx_name}' added ({', '.join(ni.columns)})",
                        new_value=", ".join(ni.columns),
                        migration_sql=f"CREATE {uq}INDEX {idx_name} ON {tbl_name} ({', '.join(ni.columns)});",
                        hint="Use CONCURRENTLY / online DDL on large production tables.",
                    )
                )
            elif idx_name not in nt.indexes:
                oi = ot.indexes[idx_name]
                changes.append(
                    SchemaChange(
                        kind="INDEX_DROPPED",
                        table=tbl_name,
                        severity="WARNING",
                        message=f"{tbl_name}: index '{idx_name}' dropped ({', '.join(oi.columns)})",
                        old_value=", ".join(oi.columns),
                        migration_sql=f"DROP INDEX {idx_name};",
                        hint="Confirm query plans do not regress after removing index.",
                    )
                )

    return SqlDiffReport(
        changes=changes,
        old_tables=old_tables,
        new_tables=new_tables,
        old_sql=old_sql,
        new_sql=new_sql,
        old_label=old_label,
        new_label=new_label,
    )
