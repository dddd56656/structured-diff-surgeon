"""Structural JSON diff with RFC 6902 paths, id-keyed array matching, and breaking-change checks."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _escape_pointer_token(token: str) -> str:
    """Escape a single RFC 6901 JSON Pointer reference token."""
    return token.replace("~", "~0").replace("/", "~1")


def _join_pointer(base: str, token: str) -> str:
    return f"{base}/{_escape_pointer_token(token)}"


def _json_type(value: Any) -> str:
    """Return canonical JSON type name (distinguishing bool from int)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _numbers_equal(old: int | float, new: int | float, abs_tol: float, rel_tol: float) -> bool:
    if old == new:
        return True
    if math.isnan(float(old)) or math.isnan(float(new)):
        return False
    return math.isclose(float(old), float(new), rel_tol=rel_tol, abs_tol=abs_tol)


def _detect_array_id_key(old_arr: list[Any], new_arr: list[Any], id_keys: tuple[str, ...]) -> str | None:
    """Return the first key in ``id_keys`` that uniquely identifies dict items in both arrays."""
    combined = old_arr + new_arr
    if not combined:
        return None
    if not all(isinstance(item, dict) for item in combined):
        return None

    for key in id_keys:
        if not all(key in item for item in combined):
            continue
        old_vals: list[Any] = []
        new_vals: list[Any] = []
        valid = True
        for item in old_arr:
            val = item[key]
            if isinstance(val, (dict, list)) or val is None:
                valid = False
                break
            old_vals.append((type(val).__name__ if isinstance(val, bool) else "scalar", val))
        if not valid:
            continue
        for item in new_arr:
            val = item[key]
            if isinstance(val, (dict, list)) or val is None:
                valid = False
                break
            new_vals.append((type(val).__name__ if isinstance(val, bool) else "scalar", val))
        if not valid:
            continue
        if len(set(old_vals)) == len(old_vals) and len(set(new_vals)) == len(new_vals):
            return key
    return None


@dataclass
class JsonChange:
    """Single structural change emitted by :func:`diff_json`."""

    op: str  # "add" | "remove" | "replace"
    path: str  # RFC 6902 JSON Pointer
    semantic_path: str  # Human-friendly path (uses [id=...] for keyed arrays)
    severity: str  # "BREAKING" | "WARNING" | "NON_BREAKING"
    reason: str
    old_value: Any = None
    new_value: Any = None
    has_old: bool = False
    has_new: bool = False
    matched_by: str | None = None
    old_type: str | None = None
    new_type: str | None = None

    def to_rfc6902(self) -> dict[str, Any]:
        """Convert to a standard RFC 6902 patch operation object."""
        if self.op == "add":
            return {"op": "add", "path": self.path, "value": self.new_value}
        if self.op == "remove":
            return {"op": "remove", "path": self.path}
        return {"op": "replace", "path": self.path, "value": self.new_value}

    def to_dict(self) -> dict[str, Any]:
        """Serialize change details to a JSON-friendly dictionary."""
        return {
            "op": self.op,
            "path": self.path,
            "semantic_path": self.semantic_path,
            "severity": self.severity,
            "reason": self.reason,
            "old_value": self.old_value if self.has_old else None,
            "new_value": self.new_value if self.has_new else None,
            "has_old": self.has_old,
            "has_new": self.has_new,
            "matched_by": self.matched_by,
            "old_type": self.old_type,
            "new_type": self.new_type,
        }


@dataclass
class JsonDiffReport:
    """Result of comparing two JSON documents."""

    changes: list[JsonChange]
    reordered_arrays: list[dict[str, Any]] = field(default_factory=list)
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    id_keys: tuple[str, ...] = ("id",)
    old_pretty: str = ""
    new_pretty: str = ""
    old_label: str = "old.json"
    new_label: str = "new.json"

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

    def to_rfc6902(self) -> list[dict[str, Any]]:
        return [c.to_rfc6902() for c in self.changes]

    def summary(self) -> dict[str, int]:
        return {
            "total": len(self.changes),
            "breaking": self.breaking_count,
            "warning": self.warning_count,
            "non_breaking": self.non_breaking_count,
            "add": sum(1 for c in self.changes if c.op == "add"),
            "remove": sum(1 for c in self.changes if c.op == "remove"),
            "replace": sum(1 for c in self.changes if c.op == "replace"),
            "reordered_arrays": len(self.reordered_arrays),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "old_label": self.old_label,
            "new_label": self.new_label,
            "abs_tol": self.abs_tol,
            "rel_tol": self.rel_tol,
            "id_keys": list(self.id_keys),
            "summary": self.summary(),
            "changes": [c.to_dict() for c in self.changes],
            "reordered_arrays": list(self.reordered_arrays),
            "rfc6902": self.to_rfc6902(),
        }


def _classify_replace(old_val: Any, new_val: Any) -> tuple[str, str]:
    old_t = _json_type(old_val)
    new_t = _json_type(new_val)
    if old_t != new_t:
        if old_t == "integer" and new_t == "number":
            return "WARNING", "type_widened: integer -> number"
        return "BREAKING", f"type_changed: {old_t} -> {new_t}"
    return "NON_BREAKING", "value_changed"


def _diff_recursive(
    old: Any,
    new: Any,
    pointer: str,
    semantic_path: str,
    abs_tol: float,
    rel_tol: float,
    id_keys: tuple[str, ...],
    changes: list[JsonChange],
    reordered: list[dict[str, Any]],
) -> None:
    if isinstance(old, dict) and isinstance(new, dict):
        # Key-order-insensitive comparison with deterministic sorted traversal.
        all_keys = sorted(set(old.keys()) | set(new.keys()))
        for key in all_keys:
            child_ptr = _join_pointer(pointer, key)
            child_sem = _join_pointer(semantic_path, key)
            in_old = key in old
            in_new = key in new
            if in_old and not in_new:
                changes.append(
                    JsonChange(
                        op="remove",
                        path=child_ptr,
                        semantic_path=child_sem,
                        severity="BREAKING",
                        reason="key_removed",
                        old_value=old[key],
                        has_old=True,
                        old_type=_json_type(old[key]),
                    )
                )
            elif in_new and not in_old:
                changes.append(
                    JsonChange(
                        op="add",
                        path=child_ptr,
                        semantic_path=child_sem,
                        severity="NON_BREAKING",
                        reason="key_added",
                        new_value=new[key],
                        has_new=True,
                        new_type=_json_type(new[key]),
                    )
                )
            else:
                _diff_recursive(
                    old[key],
                    new[key],
                    child_ptr,
                    child_sem,
                    abs_tol,
                    rel_tol,
                    id_keys,
                    changes,
                    reordered,
                )
        return

    if isinstance(old, list) and isinstance(new, list):
        key_name = _detect_array_id_key(old, new, id_keys)
        if key_name is not None:
            def _mk(item: dict[str, Any]) -> tuple[str, Any]:
                val = item[key_name]
                return ("bool" if isinstance(val, bool) else "scalar", val)

            old_map = {_mk(item): (idx, item) for idx, item in enumerate(old)}
            new_map = {_mk(item): (idx, item) for idx, item in enumerate(new)}

            common_old_order = [k for k in (_mk(it) for it in old) if k in new_map]
            common_new_order = [k for k in (_mk(it) for it in new) if k in old_map]
            if common_old_order != common_new_order:
                reordered.append(
                    {
                        "path": pointer or "/",
                        "key": key_name,
                        "old_order": [k[1] for k in common_old_order],
                        "new_order": [k[1] for k in common_new_order],
                    }
                )

            for raw_key, (old_idx, old_item) in old_map.items():
                key_val = raw_key[1]
                sem_item = f"{semantic_path}[{key_name}={key_val}]"
                if raw_key not in new_map:
                    changes.append(
                        JsonChange(
                            op="remove",
                            path=_join_pointer(pointer, str(old_idx)),
                            semantic_path=sem_item,
                            severity="WARNING",
                            reason=f"array_item_removed ({key_name}={key_val})",
                            old_value=old_item,
                            has_old=True,
                            matched_by=key_name,
                            old_type=_json_type(old_item),
                        )
                    )
                else:
                    new_idx, new_item = new_map[raw_key]
                    _diff_recursive(
                        old_item,
                        new_item,
                        _join_pointer(pointer, str(new_idx)),
                        sem_item,
                        abs_tol,
                        rel_tol,
                        id_keys,
                        changes,
                        reordered,
                    )

            for raw_key, (new_idx, new_item) in new_map.items():
                if raw_key not in old_map:
                    key_val = raw_key[1]
                    changes.append(
                        JsonChange(
                            op="add",
                            path=_join_pointer(pointer, str(new_idx)),
                            semantic_path=f"{semantic_path}[{key_name}={key_val}]",
                            severity="NON_BREAKING",
                            reason=f"array_item_added ({key_name}={key_val})",
                            new_value=new_item,
                            has_new=True,
                            matched_by=key_name,
                            new_type=_json_type(new_item),
                        )
                    )
            return

        # Positional array diff fallback.
        min_len = min(len(old), len(new))
        for idx in range(min_len):
            _diff_recursive(
                old[idx],
                new[idx],
                _join_pointer(pointer, str(idx)),
                _join_pointer(semantic_path, str(idx)),
                abs_tol,
                rel_tol,
                id_keys,
                changes,
                reordered,
            )
        if len(new) > len(old):
            for idx in range(min_len, len(new)):
                changes.append(
                    JsonChange(
                        op="add",
                        path=_join_pointer(pointer, str(idx)),
                        semantic_path=_join_pointer(semantic_path, str(idx)),
                        severity="NON_BREAKING",
                        reason="array_element_added",
                        new_value=new[idx],
                        has_new=True,
                        new_type=_json_type(new[idx]),
                    )
                )
        elif len(old) > len(new):
            for idx in range(min_len, len(old)):
                changes.append(
                    JsonChange(
                        op="remove",
                        path=_join_pointer(pointer, str(idx)),
                        semantic_path=_join_pointer(semantic_path, str(idx)),
                        severity="WARNING",
                        reason="array_element_removed",
                        old_value=old[idx],
                        has_old=True,
                        old_type=_json_type(old[idx]),
                    )
                )
        return

    # Scalar or mismatched container types.
    if _is_number(old) and _is_number(new):
        if _numbers_equal(old, new, abs_tol=abs_tol, rel_tol=rel_tol):
            return
        severity, reason = _classify_replace(old, new)
        changes.append(
            JsonChange(
                op="replace",
                path=pointer,
                semantic_path=semantic_path or "/",
                severity=severity,
                reason=reason,
                old_value=old,
                new_value=new,
                has_old=True,
                has_new=True,
                old_type=_json_type(old),
                new_type=_json_type(new),
            )
        )
        return

    if _json_type(old) != _json_type(new) or old != new:
        severity, reason = _classify_replace(old, new)
        changes.append(
            JsonChange(
                op="replace",
                path=pointer,
                semantic_path=semantic_path or "/",
                severity=severity,
                reason=reason,
                old_value=old,
                new_value=new,
                has_old=True,
                has_new=True,
                old_type=_json_type(old),
                new_type=_json_type(new),
            )
        )


def diff_json(
    old: Any,
    new: Any,
    *,
    abs_tol: float = 0.0,
    rel_tol: float = 0.0,
    id_keys: tuple[str, ...] = ("id",),
    old_label: str = "old.json",
    new_label: str = "new.json",
) -> JsonDiffReport:
    """Compute a structural diff between two decoded JSON values."""
    changes: list[JsonChange] = []
    reordered: list[dict[str, Any]] = []
    _diff_recursive(old, new, "", "", abs_tol, rel_tol, id_keys, changes, reordered)
    return JsonDiffReport(
        changes=changes,
        reordered_arrays=reordered,
        abs_tol=abs_tol,
        rel_tol=rel_tol,
        id_keys=id_keys,
        old_pretty=json.dumps(old, ensure_ascii=False, indent=2, sort_keys=True),
        new_pretty=json.dumps(new, ensure_ascii=False, indent=2, sort_keys=True),
        old_label=old_label,
        new_label=new_label,
    )


def diff_json_files(
    old_path: str | Path,
    new_path: str | Path,
    *,
    abs_tol: float = 0.0,
    rel_tol: float = 0.0,
    id_keys: tuple[str, ...] = ("id",),
) -> JsonDiffReport:
    """Load two JSON files from disk and compute their structural diff."""
    p_old = Path(old_path)
    p_new = Path(new_path)
    old_data = json.loads(p_old.read_text(encoding="utf-8"))
    new_data = json.loads(p_new.read_text(encoding="utf-8"))
    return diff_json(
        old_data,
        new_data,
        abs_tol=abs_tol,
        rel_tol=rel_tol,
        id_keys=id_keys,
        old_label=p_old.name,
        new_label=p_new.name,
    )
