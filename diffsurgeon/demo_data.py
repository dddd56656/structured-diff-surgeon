"""Built-in realistic demo fixtures for ``structured-diff-surgeon demo``."""

from __future__ import annotations

DEMO_NOISY_DOC = (
    "\x1b[36mACME Enterprise Architecture Spec — v2.4\x1b[0m\n"
    "Generated on: 2026-12-01 09:15:22 UTC\n"
    "CONFIDENTIAL — INTERNAL USE ONLY\n"
    "\n"
    "# 1. Executive Summary\n"
    "\n"
    "The document ingestion pipeline handles multi-\n"
    "page contracts exported from PDF, DOCX, and OCR engines.\n"
    "Structured diffing removes noisy formatting artifacts before LLM\n"
    "summarization and human review.\n"
    "\n"
    "\n"
    "\n"
    "Page 1 of 4\n"
    "ACME Corp · All Rights Reserved · Do Not Distribute\n"
    "\f"
    "ACME Enterprise Architecture Spec — v2.4\n"
    "Generated on: 2026-12-01 09:15:23 UTC\n"
    "CONFIDENTIAL — INTERNAL USE ONLY\n"
    "\n"
    "# 2. Normalization Pipeline\n"
    "\n"
    "Every input stream undergoes deterministic pre-\n"
    "processing including ANSI stripping, page-edge header detec-\n"
    "tion, and broken hyphenation repair.\n"
    "\n"
    "```python\n"
    "# Preserved verbatim inside code fences!\n"
    "def normalize_chunk(raw: str) -> str:\n"
    "    return raw.strip()\n"
    "```\n"
    "\n"
    "Page 2 of 4\n"
    "ACME Corp · All Rights Reserved · Do Not Distribute\n"
    "\f"
    "ACME Enterprise Architecture Spec — v2.4\n"
    "Generated on: 2026-12-01 09:15:24 UTC\n"
    "CONFIDENTIAL — INTERNAL USE ONLY\n"
    "\n"
    "# 3. Evaluation Benchmarks\n"
    "\n"
    "Noise removal cuts token overhead by eliminating redundant run-\n"
    "ning chrome and boilerplate disclaimers across long reports.\n"
    "\n"
    "- Precision on running headers: 99.2%\n"
    "- Recall on broken hyphenations: 97.8%\n"
    "\n"
    "Page 3 of 4\n"
    "ACME Corp · All Rights Reserved · Do Not Distribute\n"
    "\f"
    "ACME Enterprise Architecture Spec — v2.4\n"
    "Generated on: 2026-12-01 09:15:25 UTC\n"
    "CONFIDENTIAL — INTERNAL USE ONLY\n"
    "\n"
    "# 4. Rollout Checklist\n"
    "\n"
    "Enable pre-cleaning prior to semantic Markdown comparison to\n"
    "prevent false-positive PR comments caused by export timestamps.\n"
    "\n"
    "第 4 页 / 共 4 页\n"
    "ACME Corp · All Rights Reserved · Do Not Distribute\n"
)

DEMO_MD_OLD = """# Service Specification

Overview of the document diff service.

## Architecture

The gateway validates requests and routes them to stateless workers.

```python
def score_diff(lines_changed: int) -> float:
    return min(1.0, lines_changed / 100.0)
```

## Pricing & SLA

| Tier | QPS Limit | Latency P99 | Monthly Fee |
| --- | --- | --- | --- |
| Starter | 20 | 450ms | $49 |
| Pro | 120 | 280ms | $199 |
| Enterprise | 500 | 180ms | $799 |

## Security Notes

All payloads are processed in memory without third-party storage.

## Legacy XML Adapter

Supports SOAP 1.1 envelope normalization for legacy banks.
"""

DEMO_MD_NEW = """# Service Specification

Overview of the document diff service.

## Security Notes

All payloads are processed in memory without third-party storage.

## Architecture

The gateway validates requests, enforces idempotency keys, and routes them to stateless workers.

```python
def score_diff(lines_changed: int, breaking: bool = False) -> float:
    base = min(1.0, lines_changed / 80.0)
    return 1.0 if breaking else base
```

## Pricing & SLA

| Tier | QPS Limit | Latency P99 | Monthly Fee | Support |
| --- | --- | --- | --- | --- |
| Starter | 25 | 450ms | $49 | Email |
| Pro | 200 | 190ms | $229 | 24x7 |
| Enterprise | 500 | 180ms | $799 | Dedicated |

## Observability

Exports OpenTelemetry spans and Prometheus counters for diff latency.
"""

DEMO_JSON_OLD = {
    "api_version": "1.2",
    "deprecated_flag": True,
    "timeout_ms": 3000,
    "threshold": 0.85,
    "features": {
        "markdown_diff": True,
        "sql_diff": False,
    },
    "endpoints": [
        {"id": "clean", "path": "/v1/clean", "rate_limit": 60, "enabled": True},
        {"id": "diff-md", "path": "/v1/diff/md", "rate_limit": 40, "enabled": True},
        {"id": "legacy-xml", "path": "/v1/xml", "rate_limit": 10, "enabled": True},
    ],
}

DEMO_JSON_NEW = {
    "threshold": 0.8500001,
    "api_version": 2,
    "timeout_ms": 5000,
    "features": {
        "markdown_diff": True,
        "sql_diff": True,
        "html_export": True,
    },
    "endpoints": [
        {"id": "diff-md", "path": "/v2/diff/md", "rate_limit": 100, "enabled": True},
        {"id": "clean", "path": "/v1/clean", "rate_limit": 60, "enabled": True},
        {"id": "diff-sql", "path": "/v2/diff/sql", "rate_limit": 50, "enabled": True},
    ],
}

DEMO_SQL_OLD = """-- Core schema v1
CREATE TABLE users (
    id BIGINT PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    display_name VARCHAR(120),
    legacy_token VARCHAR(64),
    role VARCHAR(32) DEFAULT 'member',
    score NUMERIC(10, 2) DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE documents (
    id BIGSERIAL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    title VARCHAR(255) NOT NULL,
    body TEXT,
    status VARCHAR(24) DEFAULT 'draft'
);

CREATE INDEX idx_docs_owner ON documents (owner_id);
"""

DEMO_SQL_NEW = """-- Core schema v2
CREATE TABLE users (
    id BIGINT PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    display_name VARCHAR(80) NOT NULL,
    role VARCHAR(32) NOT NULL DEFAULT 'viewer',
    score NUMERIC(12, 4) DEFAULT 0,
    last_login_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE documents (
    id BIGSERIAL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    title VARCHAR(512) NOT NULL,
    body TEXT,
    status VARCHAR(24) DEFAULT 'draft',
    checksum VARCHAR(64) NOT NULL
);

CREATE TABLE diff_audit_logs (
    id BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL,
    severity VARCHAR(16) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_docs_owner ON documents (owner_id);
CREATE INDEX idx_docs_status ON documents (status);
"""
