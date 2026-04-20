"""Extract structured AI workflow entries from fetched records."""

from __future__ import annotations

import json
import os
import ssl
import sqlite3
import urllib.error
import urllib.request
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol

import certifi

from .db import connect, init_db
from .exports import DEFAULT_EXPORT_DIR, fetch_export_records

DEFAULT_WORKFLOW_OUTPUT_PATH = DEFAULT_EXPORT_DIR / "workflows.jsonl"
DEFAULT_OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
DEFAULT_WORKFLOW_MODEL = "gpt-5.4-mini"
MAX_TEXT_CHARS = 12000


WORKFLOW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "task_type": {"type": "string"},
        "tools_used": {"type": "array", "items": {"type": "string"}},
        "workflow_summary": {"type": "string"},
        "workflow_steps": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "task_type",
        "tools_used",
        "workflow_summary",
        "workflow_steps",
        "tags",
    ],
}


class WorkflowExtractor(Protocol):
    def extract(self, record: dict[str, Any]) -> dict[str, Any]: ...


@dataclass(frozen=True)
class WorkflowExtractionConfig:
    provider: str
    model: str
    api_key: str | None
    responses_url: str


@dataclass(frozen=True)
class WorkflowExtractionResult:
    output_path: Path
    records_read: int
    workflows_exported: int


@dataclass(frozen=True)
class TopWorkflowExtractionResult:
    documents_selected: int
    workflows_created: int
    workflows_total: int


class OpenAIWorkflowExtractor:
    """OpenAI Responses API-backed workflow extractor."""

    def __init__(self, config: WorkflowExtractionConfig) -> None:
        if not config.api_key:
            raise ValueError("OPENAI_API_KEY is required for workflow extraction")
        self._config = config

    def extract(self, record: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self._config.model,
            "instructions": (
                "Extract AI workflow metadata from fetched link content. "
                "Return only fields that are supported by the schema. "
                "Use concise values. If a field is not identifiable, use an empty "
                "string or empty array as appropriate."
            ),
            "input": _build_prompt(record),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "workflow_entry",
                    "strict": True,
                    "schema": WORKFLOW_SCHEMA,
                }
            },
        }
        raw_response = _post_json(
            url=self._config.responses_url,
            api_key=self._config.api_key,
            payload=payload,
        )
        return _parse_workflow_response(raw_response)


def load_workflow_config(environ: dict[str, str] | None = None) -> WorkflowExtractionConfig:
    """Load LLM workflow extraction config from environment."""
    env = environ if environ is not None else os.environ
    return WorkflowExtractionConfig(
        provider=env.get("WORKFLOW_LLM_PROVIDER", "openai").strip().lower(),
        model=env.get("WORKFLOW_LLM_MODEL", DEFAULT_WORKFLOW_MODEL).strip(),
        api_key=env.get("OPENAI_API_KEY", "").strip() or None,
        responses_url=env.get(
            "OPENAI_RESPONSES_URL",
            DEFAULT_OPENAI_RESPONSES_URL,
        ).strip(),
    )


def build_workflow_extractor(
    config: WorkflowExtractionConfig | None = None,
) -> WorkflowExtractor:
    """Create a workflow extractor from configuration."""
    settings = config or load_workflow_config()
    if settings.provider != "openai":
        raise ValueError("WORKFLOW_LLM_PROVIDER currently supports only 'openai'")
    return OpenAIWorkflowExtractor(settings)


def extract_workflows(
    db_path: Path | str,
    output_path: Path | str = DEFAULT_WORKFLOW_OUTPUT_PATH,
    input_jsonl: Path | str | None = None,
    limit: int | None = None,
    platform: str | None = None,
    extractor: WorkflowExtractor | None = None,
) -> WorkflowExtractionResult:
    """Extract structured workflow records and write them to JSONL."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")

    records = list(_load_records(db_path=db_path, input_jsonl=input_jsonl))
    selected_records = _filter_records(records, limit=limit, platform=platform)
    workflow_extractor = extractor or build_workflow_extractor()

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)

    exported = 0
    with destination.open("w", encoding="utf-8") as handle:
        for record in selected_records:
            extracted = workflow_extractor.extract(record)
            workflow = _merge_workflow(record, extracted)
            handle.write(json.dumps(workflow, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
            exported += 1

    return WorkflowExtractionResult(
        output_path=destination,
        records_read=len(selected_records),
        workflows_exported=exported,
    )


def extract_top_workflows(
    db_path: Path | str,
    category: str | None = None,
    limit: int = 10,
    min_score: float = 0.6,
    primary_only: bool = True,
    exclude_weak: bool = True,
    refresh: bool = False,
    extractor: WorkflowExtractor | None = None,
) -> TopWorkflowExtractionResult:
    """Extract workflows from top-ranked semantic documents into workflow_entries."""
    init_db(db_path)
    workflow_extractor = extractor or build_workflow_extractor()
    with closing(connect(db_path)) as conn, conn:
        before = _count(conn, "workflow_entries")
        documents = _top_workflow_documents(
            conn,
            category=category,
            limit=limit,
            min_score=min_score,
            primary_only=primary_only,
            exclude_weak=exclude_weak,
            refresh=refresh,
        )
        for document in documents:
            record = _workflow_record_from_document(document)
            extracted = workflow_extractor.extract(record)
            _upsert_workflow_entry(conn, int(document["document_id"]), extracted)
        after = _count(conn, "workflow_entries")
    return TopWorkflowExtractionResult(
        documents_selected=len(documents),
        workflows_created=after - before,
        workflows_total=after,
    )


def inspect_workflows(
    db_path: Path | str,
    limit: int = 20,
    category: str | None = None,
) -> list[sqlite3.Row]:
    """Inspect extracted workflow entries."""
    init_db(db_path)
    filters = ["1 = 1"]
    params: list[object] = []
    if category:
        filters.append(
            """
            EXISTS (
                SELECT 1
                FROM document_categories AS dc
                JOIN categories AS c ON c.id = dc.category_id
                WHERE dc.document_id = documents.id
                  AND c.name = ?
            )
            """
        )
        params.append(category)
    params.append(limit)
    with closing(connect(db_path)) as conn:
        return conn.execute(
            f"""
            SELECT
                workflow_entries.id,
                workflow_entries.document_id,
                workflow_entries.task_type,
                workflow_entries.workflow_summary,
                workflow_entries.tools_used_json,
                workflow_entries.workflow_steps_json,
                workflow_entries.tags_json,
                workflow_entries.confidence,
                workflow_entries.usefulness_score,
                documents.doc_type,
                documents.platform,
                documents.url
            FROM workflow_entries
            JOIN documents ON documents.id = workflow_entries.document_id
            WHERE {' AND '.join(filters)}
            ORDER BY workflow_entries.updated_at DESC, workflow_entries.id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()


def format_workflows(rows: list[sqlite3.Row]) -> str:
    if not rows:
        return "No workflows found."
    blocks = []
    for row in rows:
        blocks.append(
            "\n".join(
                [
                    f"workflow_id: {row['id']}",
                    f"  document_id: {row['document_id']}",
                    f"  doc_type: {row['doc_type']}",
                    f"  platform: {row['platform']}",
                    f"  url: {row['url'] or '-'}",
                    f"  task_type: {row['task_type']}",
                    f"  workflow_summary: {row['workflow_summary']}",
                    "  workflow_steps: "
                    + ", ".join(_json_list(row["workflow_steps_json"])),
                    "  tools_used: "
                    + ", ".join(_json_list(row["tools_used_json"])),
                    "  tags: " + ", ".join(_json_list(row["tags_json"])),
                ]
            )
        )
    return "\n\n".join(blocks)


def _load_records(
    db_path: Path | str,
    input_jsonl: Path | str | None,
) -> Iterable[dict[str, Any]]:
    if input_jsonl is None:
        yield from fetch_export_records(db_path)
        return

    source = Path(input_jsonl)
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL at {source}:{line_number}") from exc
            if not isinstance(payload, dict):
                raise ValueError(f"JSONL row must be an object at {source}:{line_number}")
            yield payload


def _filter_records(
    records: list[dict[str, Any]],
    limit: int | None,
    platform: str | None,
) -> list[dict[str, Any]]:
    filtered = [
        record
        for record in records
        if platform is None or record.get("platform") == platform
    ]
    if limit is not None:
        return filtered[:limit]
    return filtered


def _merge_workflow(
    record: dict[str, Any],
    extracted: dict[str, Any],
) -> dict[str, Any]:
    return {
        "link_id": record.get("link_id"),
        "source_url": record.get("final_url") or record.get("original_url"),
        "original_url": record.get("original_url"),
        "platform": record.get("platform"),
        "task_type": str(extracted.get("task_type") or ""),
        "tools_used": _string_list(extracted.get("tools_used")),
        "workflow_summary": str(extracted.get("workflow_summary") or ""),
        "workflow_steps": _string_list(extracted.get("workflow_steps")),
        "tags": _string_list(extracted.get("tags")),
    }


def _build_prompt(record: dict[str, Any]) -> str:
    text_content = str(
        record.get("combined_context")
        or record.get("combined_text")
        or record.get("clean_main_text")
        or record.get("text_content")
        or ""
    )[:MAX_TEXT_CHARS]
    context = {
        "link_id": record.get("link_id"),
        "platform": record.get("platform"),
        "title": record.get("title"),
        "source_url": record.get("final_url") or record.get("original_url"),
        "repo_owner": record.get("repo_owner"),
        "repo_name": record.get("repo_name"),
        "repo_description": record.get("repo_description"),
        "x_author": record.get("x_author"),
        "quoted_post_id": record.get("quoted_post_id"),
        "quoted_author": record.get("quoted_author"),
        "quoted_created_at": record.get("quoted_created_at"),
        "quoted_text": record.get("quoted_text"),
        "combined_text": record.get("combined_text"),
        "linked_contents": record.get("linked_contents_json"),
        "combined_context": record.get("combined_context"),
        "text_content": text_content,
    }
    return (
        "Analyze this fetched record and extract the AI workflow it describes. "
        "Focus on the practical task, tools, steps, and tags.\n\n"
        + json.dumps(context, ensure_ascii=False, sort_keys=True)
    )


def _post_json(
    url: str,
    api_key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ai-link-ingestor/0.1.0",
        },
        method="POST",
    )
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=60, context=context) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI API request failed with HTTP {exc.code}: {body}") from exc

    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise RuntimeError("OpenAI API response was not a JSON object")
    return parsed


def _parse_workflow_response(response: dict[str, Any]) -> dict[str, Any]:
    output_text = response.get("output_text")
    if not isinstance(output_text, str):
        output_text = _extract_output_text(response)
    try:
        parsed = json.loads(output_text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("LLM response was not valid workflow JSON") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("LLM workflow response was not a JSON object")
    return parsed


def _extract_output_text(response: dict[str, Any]) -> str:
    chunks = []
    for item in response.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                chunks.append(text)
    if not chunks:
        raise RuntimeError("OpenAI API response did not include output text")
    return "".join(chunks)


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _top_workflow_documents(
    conn: sqlite3.Connection,
    category: str | None,
    limit: int,
    min_score: float,
    primary_only: bool,
    exclude_weak: bool,
    refresh: bool,
) -> list[sqlite3.Row]:
    filters = ["scores.overall_score >= ?"]
    params: list[object] = [min_score]
    if category:
        filters.append("categories.name = ?")
        params.append(category)
    if primary_only:
        filters.append("document_categories.is_primary = 1")
    if exclude_weak:
        filters.append("documents.quality_status != 'weak'")
    if not refresh:
        filters.append(
            "NOT EXISTS (SELECT 1 FROM workflow_entries WHERE workflow_entries.document_id = documents.id)"
        )
    params.append(limit)

    return conn.execute(
        f"""
        SELECT
            documents.id AS document_id,
            documents.doc_type,
            documents.platform,
            documents.url,
            documents.title,
            documents.author,
            documents.text_content,
            scores.overall_score,
            categories.name AS category,
            document_categories.confidence,
            GROUP_CONCAT(DISTINCT tags.name) AS tags
        FROM document_scores AS scores
        JOIN documents ON documents.id = scores.document_id
        JOIN document_categories ON document_categories.document_id = documents.id
        JOIN categories ON categories.id = document_categories.category_id
        LEFT JOIN document_tags ON document_tags.document_id = documents.id
        LEFT JOIN tags ON tags.id = document_tags.tag_id
        WHERE {' AND '.join(filters)}
        GROUP BY documents.id
        ORDER BY scores.overall_score DESC, documents.id DESC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()


def _workflow_record_from_document(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "link_id": row["document_id"],
        "document_id": row["document_id"],
        "source_url": row["url"],
        "platform": row["platform"],
        "doc_type": row["doc_type"],
        "title": row["title"],
        "author": row["author"],
        "category": row["category"],
        "category_confidence": row["confidence"],
        "score": row["overall_score"],
        "tags": [tag for tag in str(row["tags"] or "").split(",") if tag],
        "text_content": row["text_content"],
    }


def _upsert_workflow_entry(
    conn: sqlite3.Connection,
    document_id: int,
    extracted: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO workflow_entries (
            document_id,
            task_type,
            workflow_summary,
            tools_used_json,
            workflow_steps_json,
            tags_json,
            confidence,
            usefulness_score,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(document_id) DO UPDATE SET
            task_type = excluded.task_type,
            workflow_summary = excluded.workflow_summary,
            tools_used_json = excluded.tools_used_json,
            workflow_steps_json = excluded.workflow_steps_json,
            tags_json = excluded.tags_json,
            confidence = excluded.confidence,
            usefulness_score = excluded.usefulness_score,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            document_id,
            str(extracted.get("task_type") or ""),
            str(extracted.get("workflow_summary") or ""),
            json.dumps(_string_list(extracted.get("tools_used")), ensure_ascii=False),
            json.dumps(_string_list(extracted.get("workflow_steps")), ensure_ascii=False),
            json.dumps(_string_list(extracted.get("tags")), ensure_ascii=False),
            float(extracted.get("confidence") or 0.7),
            float(extracted.get("usefulness_score") or 0.7),
        ),
    )


def _json_list(value: object) -> list[str]:
    try:
        parsed = json.loads(str(value or "[]"))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed]


def _count(conn: sqlite3.Connection, table_name: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) AS count FROM {table_name}").fetchone()["count"])
