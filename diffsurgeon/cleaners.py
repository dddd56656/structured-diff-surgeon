"""Document noise & boilerplate cleaner for long multi-page texts.

Auto-detects and removes ANSI escape codes, broken line-wrap hyphenations,
running headers/footers, page numbers, standalone timestamps, duplicate
boilerplate lines, and excess blank lines while reporting exact removal metrics.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

# ANSI escape sequences (OSC, CSI, and simple 2-byte ESC codes).
_ANSI_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ANSI_SIMPLE_RE = re.compile(r"\x1b[@-Z\\-_]")

# Broken line-wrap hyphenation: word ending with '-' followed by newline + lowercase word.
_HYPHEN_WRAP_RE = re.compile(r"([A-Za-z]{2,})-\n[ \t]*([a-z]{2,})")

# Fence delimiter for Markdown code blocks (never alter code content).
_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")

# Markdown structural lines that must not be mistaken for running headers/boilerplate.
_MD_HEADING_RE = re.compile(r"^[ \t]*#{1,6}[ \t]+\S")
_MD_TABLE_SEP_RE = re.compile(r"^[ \t]*\|?[\s:]*-{2,}[\s:]*(\|[\s:]*-{2,}[\s:]*)+\|?[ \t]*$")
_MD_HR_RE = re.compile(r"^[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_MD_LIST_RE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")

# Standalone page numbers (English & Chinese formats).
_PAGE_NUMBER_RES = [
    re.compile(r"^\s*(?:page|p\.?|pg\.?)\s*\d+(?:\s*(?:of|/)\s*\d+)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*[-–—=]{1,3}\s*\d+\s*[-–—=]{1,3}\s*$"),
    re.compile(r"^\s*\[\s*\d+\s*\]\s*$"),
    re.compile(r"^\s*\d+\s*(?:of|/)\s*\d+\s*$", re.IGNORECASE),
    re.compile(r"^\s*第\s*\d+\s*页(?:\s*[/／共(（]\s*(?:共\s*)?\d+\s*页[)）]?)?\s*$"),
    re.compile(r"^\s*[-–—]\s*第\s*\d+\s*页\s*[-–—]\s*$"),
]

# Timestamps & export metadata lines.
_TIMESTAMP_INLINE_RE = re.compile(
    r"(?:"
    r"\b\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?\b"
    r"|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}\s+\d{2}:\d{2}(?::\d{2})?(?:\s*(?:GMT|UTC|[+-]\d{4}))?\b"
    r"|\b\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?\b"
    r")",
    re.IGNORECASE,
)

_TIMESTAMP_LINE_RES = [
    re.compile(
        r"^\s*(?:(?:generated|printed|exported|created|modified|updated|timestamp|run\s+at|last\s+updated|report\s+date)"
        r"(?:\s+(?:on|at))?\s*[:：]\s*|生成时间\s*[:：]\s*|导出时间\s*[:：]\s*|更新时间\s*[:：]\s*|打印时间\s*[:：]\s*)"
        r".*\d{4}[-/]\d{1,2}[-/]\d{1,2}.*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:generated|printed|exported|last\s+updated)\s+(?:on|at)\s+.*\d{4}.*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?\s*$"
    ),
    re.compile(
        r"^\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}\s+\d{2}:\d{2}(?::\d{2})?(?:\s*(?:GMT|UTC|[+-]\d{4}))?\s*$",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*\[\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?\]\s*$"),
]

# High-confidence boilerplate cues (matched case-insensitively on normalized lines).
_BOILERPLATE_HINT_RE = re.compile(
    r"(?:"
    r"\bconfidential\b|\binternal\s+use\s+only\b|\bproprietary\b|\bdo\s+not\s+distribute\b"
    r"|\ball\s+rights\s+reserved\b|\bcopyright\s*(?:©|\(c\))?\s*\d{4}\b|\belectronically\s+generated\b"
    r"|\bpowered\s+by\b|\bend\s+of\s+page\b|\bpage\s+\d+\s+of\s+\d+\b|\bstrictly\s+confidential\b"
    r"|版权所有|内部资料|绝密|机密|请勿外传|仅供内部使用|本文档由系统自动生成|保留所有权利"
    r")",
    re.IGNORECASE,
)

# Normalizers for repetition detection.
_DATE_NORM_RE = re.compile(
    r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?\b"
)
_TIME_NORM_RE = re.compile(r"\b\d{2}:\d{2}(?::\d{2})?\b")
_NUM_NORM_RE = re.compile(r"\d+")
_WS_NORM_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class CleanConfig:
    """Configuration options for :func:`clean_document`."""

    strip_ansi: bool = True
    fix_hyphenations: bool = True
    strip_page_numbers: bool = True
    strip_timestamp_lines: bool = True
    normalize_inline_timestamps: bool = False
    strip_running_headers_footers: bool = True
    strip_duplicate_boilerplate: bool = True
    min_repeat: int = 3
    boilerplate_min_repeat: int = 2
    max_consecutive_blanks: int = 1
    max_samples: int = 40


@dataclass
class CleanReport:
    """Structured result and metrics produced by :func:`clean_document`."""

    cleaned_text: str
    original_lines: int
    cleaned_lines: int
    lines_removed: int
    original_chars: int
    cleaned_chars: int
    chars_removed: int
    compression_ratio: float
    line_reduction_ratio: float
    ansi_codes_removed: int = 0
    hyphenations_fixed: int = 0
    form_feeds_removed: int = 0
    inline_timestamps_normalized: int = 0
    removed_breakdown: dict[str, int] = field(default_factory=dict)
    detected_headers: list[str] = field(default_factory=list)
    detected_footers: list[str] = field(default_factory=list)
    detected_boilerplate: list[str] = field(default_factory=list)
    removed_samples: list[dict[str, Any]] = field(default_factory=list)
    original_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize metrics and summary fields to a JSON-friendly dictionary."""
        return {
            "original_lines": self.original_lines,
            "cleaned_lines": self.cleaned_lines,
            "lines_removed": self.lines_removed,
            "original_chars": self.original_chars,
            "cleaned_chars": self.cleaned_chars,
            "chars_removed": self.chars_removed,
            "compression_ratio": round(self.compression_ratio, 4),
            "line_reduction_ratio": round(self.line_reduction_ratio, 4),
            "ansi_codes_removed": self.ansi_codes_removed,
            "hyphenations_fixed": self.hyphenations_fixed,
            "form_feeds_removed": self.form_feeds_removed,
            "inline_timestamps_normalized": self.inline_timestamps_normalized,
            "removed_breakdown": dict(self.removed_breakdown),
            "detected_headers": list(self.detected_headers),
            "detected_footers": list(self.detected_footers),
            "detected_boilerplate": list(self.detected_boilerplate),
            "removed_samples": list(self.removed_samples),
        }


def _strip_ansi(text: str) -> tuple[str, int]:
    count = 0
    for pattern in (_ANSI_OSC_RE, _ANSI_CSI_RE, _ANSI_SIMPLE_RE):
        text, n = pattern.subn("", text)
        count += n
    return text, count


def _normalize_signature(line: str) -> str:
    """Normalize numbers, dates, times, and whitespace for repetition detection."""
    sig = line.strip().lower()
    sig = _DATE_NORM_RE.sub("<DATE>", sig)
    sig = _TIME_NORM_RE.sub("<TIME>", sig)
    sig = _NUM_NORM_RE.sub("<N>", sig)
    sig = _WS_NORM_RE.sub(" ", sig)
    return sig


def _is_protected_markdown_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    if _MD_HEADING_RE.match(line) or _MD_TABLE_SEP_RE.match(line) or _MD_HR_RE.match(line):
        return True
    if _FENCE_RE.match(line):
        return True
    # Pure punctuation / short code tokens like "}" or "return None" are not boilerplate.
    if not any(ch.isalnum() for ch in stripped):
        return True
    return False


def _is_page_number_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    return any(pat.match(stripped) for pat in _PAGE_NUMBER_RES)


def _is_timestamp_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 160:
        return False
    return any(pat.match(stripped) for pat in _TIMESTAMP_LINE_RES)


def _compute_fence_mask(lines: list[str]) -> list[bool]:
    """Return True for lines inside (or delimiting) fenced Markdown code blocks."""
    mask: list[bool] = []
    fence_char = ""
    fence_len = 0
    for line in lines:
        match = _FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
                mask.append(True)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and not line[match.end() :].strip():
                mask.append(True)
                fence_char = ""
                fence_len = 0
                continue
        mask.append(bool(fence_char))
    return mask


def _fix_broken_hyphenations(text: str) -> tuple[str, int]:
    """Rejoin words broken across line wraps outside fenced code blocks."""
    lines = text.split("\n")
    fence_mask = _compute_fence_mask(lines)
    out: list[str] = []
    fixed = 0
    i = 0
    while i < len(lines):
        cur = lines[i]
        if (
            i + 1 < len(lines)
            and not fence_mask[i]
            and not fence_mask[i + 1]
            and not _MD_HR_RE.match(cur)
            and not _MD_TABLE_SEP_RE.match(cur)
            and not _MD_LIST_RE.match(lines[i + 1])
            and not _MD_HEADING_RE.match(lines[i + 1])
            and not cur.rstrip().endswith("--")
        ):
            combined = f"{cur}\n{lines[i + 1]}"
            # Match only at the line boundary between cur and lines[i+1].
            end_match = re.search(r"([A-Za-z]{2,})-[ \t]*$", cur)
            start_match = re.match(r"^[ \t]*([a-z]{2,})\b", lines[i + 1])
            if end_match and start_match and not _is_timestamp_line(lines[i + 1]):
                joined_prefix = cur[: end_match.start(1)] + end_match.group(1) + start_match.group(1)
                remainder = lines[i + 1][start_match.end(1) :]
                cur = joined_prefix + remainder
                fixed += 1
                i += 2
                # Chain if a wrapped word spans multiple lines.
                while (
                    i < len(lines)
                    and not fence_mask[i]
                    and not _MD_LIST_RE.match(lines[i])
                    and not _MD_HEADING_RE.match(lines[i])
                ):
                    m1 = re.search(r"([A-Za-z]{2,})-[ \t]*$", cur)
                    m2 = re.match(r"^[ \t]*([a-z]{2,})\b", lines[i])
                    if not (m1 and m2):
                        break
                    cur = cur[: m1.start(1)] + m1.group(1) + m2.group(1) + lines[i][m2.end(1) :]
                    fixed += 1
                    i += 1
                out.append(cur)
                continue
            del combined
        out.append(cur)
        i += 1
    return "\n".join(out), fixed


# High-confidence chrome markers for non-form-feed repeated line detection.
_VERSION_TOKEN_RE = re.compile(r"\bv\d+(?:\.\d+)*\b", re.IGNORECASE)
_CHROME_CUE_RE = re.compile(
    r"(?:\bpage\b|第\s*\d+\s*页|\bv\d+(?:\.\d+)*\b|[|·—]|\s-\s|\s/\s|[:：])",
    re.IGNORECASE,
)


def _detect_page_edge_noise(
    pages: list[list[str]],
    min_repeat: int,
) -> tuple[set[str], set[str], list[str], list[str]]:
    """Detect running headers and footers across form-feed delimited pages."""
    non_empty_pages = [p for p in pages if any(line.strip() for line in p)]
    page_count = len(non_empty_pages)
    if page_count < 2:
        return set(), set(), [], []

    threshold = max(2, min_repeat) if page_count >= min_repeat else 2
    header_counts: Counter[str] = Counter()
    footer_counts: Counter[str] = Counter()
    header_examples: dict[str, str] = {}
    footer_examples: dict[str, str] = {}

    for page in non_empty_pages:
        non_empty = [
            line
            for line in page
            if line.strip()
            and not _MD_HEADING_RE.match(line)
            and not _is_page_number_line(line)
            and not _is_timestamp_line(line)
            and not _BOILERPLATE_HINT_RE.search(line)
        ]
        if page_count == 2:
            top_candidates = non_empty[:1] if len(non_empty) >= 2 else []
            bottom_candidates = non_empty[-1:] if len(non_empty) >= 3 else []
        else:
            top_candidates = non_empty[:2]
            bottom_candidates = non_empty[-2:] if len(non_empty) > 2 else []

        seen_top: set[str] = set()
        for line in top_candidates:
            if len(line.strip()) > 160 or _is_protected_markdown_line(line):
                continue
            sig = _normalize_signature(line) if page_count >= 3 else line.strip().lower()
            if sig and sig not in seen_top:
                seen_top.add(sig)
                header_counts[sig] += 1
                header_examples.setdefault(sig, line.strip())

        seen_bottom: set[str] = set()
        for line in bottom_candidates:
            if len(line.strip()) > 160 or _is_protected_markdown_line(line):
                continue
            sig = _normalize_signature(line) if page_count >= 3 else line.strip().lower()
            if sig and sig not in seen_bottom:
                seen_bottom.add(sig)
                footer_counts[sig] += 1
                footer_examples.setdefault(sig, line.strip())

    min_ratio = 0.5 if page_count >= 3 else 1.0
    header_sigs = {
        sig for sig, cnt in header_counts.items() if cnt >= threshold and (cnt / page_count) >= min_ratio
    }
    footer_sigs = {
        sig for sig, cnt in footer_counts.items() if cnt >= threshold and (cnt / page_count) >= min_ratio
    }
    return (
        header_sigs,
        footer_sigs,
        [header_examples[s] for s in sorted(header_sigs)],
        [footer_examples[s] for s in sorted(footer_sigs)],
    )


def _detect_repeated_lines_without_ff(
    lines: list[str],
    fence_mask: list[bool],
    min_repeat: int,
    boilerplate_min_repeat: int,
) -> tuple[set[str], list[str]]:
    """Detect repeated running headers/boilerplate in documents lacking form-feed markers."""
    positions: dict[str, list[int]] = {}
    examples: dict[str, str] = {}
    total = max(1, len(lines))

    for idx, line in enumerate(lines):
        if fence_mask[idx]:
            continue
        stripped = line.strip()
        if not stripped or len(stripped) > 140 or _is_protected_markdown_line(line):
            continue
        if _MD_LIST_RE.match(line) or _is_page_number_line(line) or _is_timestamp_line(line):
            continue
        sig = _normalize_signature(line)
        if not sig or len(sig) < 4:
            continue
        positions.setdefault(sig, []).append(idx)
        examples.setdefault(sig, stripped)

    detected: set[str] = set()
    for sig, idxs in positions.items():
        example = examples[sig]
        count = len(idxs)
        is_hinted = bool(_BOILERPLATE_HINT_RE.search(example))
        if is_hinted and count >= max(2, boilerplate_min_repeat):
            detected.add(sig)
            continue
        if count >= max(2, min_repeat):
            span = idxs[-1] - idxs[0]
            avg_gap = span / max(1, count - 1)
            # Only treat non-hinted repetitions as running boilerplate if spaced across the doc,
            # short/metadata-like, and carrying explicit chrome markers (never prose sentences!).
            looks_like_chrome = (
                len(example) <= 100
                and not (example.endswith(".") and len(example.split()) >= 5)
                and (bool(_CHROME_CUE_RE.search(example)) or bool(_VERSION_TOKEN_RE.search(example)) or example.isupper())
            )
            if (span / total >= 0.25 or avg_gap >= 5.0) and looks_like_chrome:
                detected.add(sig)

    return detected, [examples[s] for s in sorted(detected)]


def clean_document(text: str, config: CleanConfig | None = None) -> CleanReport:
    """Clean a noisy multi-page document and return structured removal metrics."""
    cfg = config or CleanConfig()
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    original_lines_list = normalized.split("\n") if normalized else []
    original_lines = len(original_lines_list)
    original_chars = len(normalized)

    ansi_removed = 0
    working = normalized
    if cfg.strip_ansi:
        working, ansi_removed = _strip_ansi(working)

    form_feeds_removed = working.count("\f")
    has_form_feeds = form_feeds_removed > 0

    header_sigs: set[str] = set()
    footer_sigs: set[str] = set()
    detected_headers: list[str] = []
    detected_footers: list[str] = []
    detected_boilerplate: list[str] = []

    page_count_non_empty = 0
    if cfg.strip_running_headers_footers and has_form_feeds:
        raw_pages = [p.split("\n") for p in working.split("\f")]
        page_count_non_empty = sum(1 for p in raw_pages if any(line.strip() for line in p))
        header_sigs, footer_sigs, detected_headers, detected_footers = _detect_page_edge_noise(
            raw_pages, cfg.min_repeat
        )

    # Track which raw line indices belong to the top/bottom edge of a form-feed page.
    page_top_indices: set[int] = set()
    page_bottom_indices: set[int] = set()
    raw_edge_indices: set[int] = set()
    if has_form_feeds:
        flat_lines: list[str] = []
        for page in working.split("\f"):
            page_lines = page.split("\n")
            start = len(flat_lines)
            raw_non_empty = [i for i, ln in enumerate(page_lines) if ln.strip()]
            if raw_non_empty:
                raw_edge_indices.add(start + raw_non_empty[0])
                raw_edge_indices.add(start + raw_non_empty[-1])
            non_empty_offsets = [
                i
                for i, ln in enumerate(page_lines)
                if ln.strip()
                and not _MD_HEADING_RE.match(ln)
                and not _is_page_number_line(ln)
                and not _is_timestamp_line(ln)
                and not _BOILERPLATE_HINT_RE.search(ln)
            ]
            edge_k = 1 if page_count_non_empty == 2 else 2
            for off in non_empty_offsets[:edge_k]:
                page_top_indices.add(start + off)
            if len(non_empty_offsets) > edge_k:
                for off in non_empty_offsets[-edge_k:]:
                    page_bottom_indices.add(start + off)
            flat_lines.extend(page_lines)
        working = "\n".join(flat_lines)
    else:
        flat_lines = working.split("\n") if working else []

    fence_mask = _compute_fence_mask(flat_lines)
    boilerplate_sigs: set[str] = set()
    if cfg.strip_duplicate_boilerplate:
        repeated_sigs, repeated_examples = _detect_repeated_lines_without_ff(
            flat_lines,
            fence_mask,
            min_repeat=cfg.min_repeat,
            boilerplate_min_repeat=cfg.boilerplate_min_repeat,
        )
        # Exclude signatures already classified as form-feed running headers/footers.
        boilerplate_sigs = repeated_sigs - header_sigs - footer_sigs
        detected_boilerplate = [
            ex for ex in repeated_examples if _normalize_signature(ex) in boilerplate_sigs
        ]

    breakdown: dict[str, int] = {
        "running_header": 0,
        "running_footer": 0,
        "page_number": 0,
        "timestamp": 0,
        "boilerplate": 0,
        "blank_collapse": 0,
    }
    samples: list[dict[str, Any]] = []

    def record_removal(line_no: int, category: str, content: str) -> None:
        breakdown[category] += 1
        if len(samples) < cfg.max_samples:
            samples.append(
                {
                    "line": line_no,
                    "category": category,
                    "content": content.strip()[:160],
                }
            )

    kept_lines: list[str] = []
    # Also keep track of standalone digits adjacent to form-feed boundaries as pagination.
    standalone_digit_re = re.compile(r"^\s*\d{1,5}\s*$")
    for idx, line in enumerate(flat_lines):
        line_no = idx + 1
        in_fence = fence_mask[idx]
        if in_fence:
            kept_lines.append(line)
            continue

        stripped = line.strip()
        sig = _normalize_signature(line) if stripped else ""
        edge_sig = (
            (_normalize_signature(line) if page_count_non_empty >= 3 else stripped.lower())
            if stripped
            else ""
        )

        if cfg.strip_page_numbers and stripped:
            if _is_page_number_line(line) or (
                has_form_feeds and idx in raw_edge_indices and standalone_digit_re.match(line)
            ):
                record_removal(line_no, "page_number", line)
                continue

        if cfg.strip_timestamp_lines and stripped and _is_timestamp_line(line):
            record_removal(line_no, "timestamp", line)
            continue

        if cfg.strip_running_headers_footers and edge_sig:
            if idx in page_top_indices and edge_sig in header_sigs:
                record_removal(line_no, "running_header", line)
                continue
            if idx in page_bottom_indices and edge_sig in footer_sigs:
                record_removal(line_no, "running_footer", line)
                continue

        if cfg.strip_duplicate_boilerplate and sig and sig in boilerplate_sigs:
            record_removal(line_no, "boilerplate", line)
            continue

        kept_lines.append(line)

    cleaned = "\n".join(kept_lines)

    hyphenations_fixed = 0
    if cfg.fix_hyphenations and cleaned:
        cleaned, hyphenations_fixed = _fix_broken_hyphenations(cleaned)

    inline_ts_norm = 0
    if cfg.normalize_inline_timestamps and cleaned:
        ts_lines = cleaned.split("\n")
        ts_fence = _compute_fence_mask(ts_lines)
        for i, ln in enumerate(ts_lines):
            if not ts_fence[i]:
                ts_lines[i], n = _TIMESTAMP_INLINE_RE.subn("<TIMESTAMP>", ln)
                inline_ts_norm += n
        cleaned = "\n".join(ts_lines)

    # Collapse excess consecutive blank lines and trim outer blank lines.
    collapsed: list[str] = []
    blank_run = 0
    for idx, ln in enumerate(cleaned.split("\n") if cleaned else []):
        if not ln.strip():
            blank_run += 1
            if blank_run > cfg.max_consecutive_blanks:
                breakdown["blank_collapse"] += 1
                continue
            collapsed.append("")
        else:
            blank_run = 0
            collapsed.append(ln.rstrip())
    while collapsed and not collapsed[0].strip():
        collapsed.pop(0)
        breakdown["blank_collapse"] += 1
    while collapsed and not collapsed[-1].strip():
        collapsed.pop()
        breakdown["blank_collapse"] += 1

    cleaned_text = "\n".join(collapsed)
    cleaned_lines = len(collapsed)
    lines_removed = max(0, original_lines - cleaned_lines)
    cleaned_chars = len(cleaned_text)
    chars_removed = max(0, original_chars - cleaned_chars)
    compression_ratio = (chars_removed / original_chars) if original_chars > 0 else 0.0
    line_reduction_ratio = (lines_removed / original_lines) if original_lines > 0 else 0.0

    # Strip zero-count keys? Keep all canonical keys for predictable tables/JSON.
    return CleanReport(
        cleaned_text=cleaned_text,
        original_lines=original_lines,
        cleaned_lines=cleaned_lines,
        lines_removed=lines_removed,
        original_chars=original_chars,
        cleaned_chars=cleaned_chars,
        chars_removed=chars_removed,
        compression_ratio=compression_ratio,
        line_reduction_ratio=line_reduction_ratio,
        ansi_codes_removed=ansi_removed,
        hyphenations_fixed=hyphenations_fixed,
        form_feeds_removed=form_feeds_removed,
        inline_timestamps_normalized=inline_ts_norm,
        removed_breakdown=breakdown,
        detected_headers=detected_headers,
        detected_footers=detected_footers,
        detected_boilerplate=detected_boilerplate,
        removed_samples=samples,
        original_text=normalized,
    )
