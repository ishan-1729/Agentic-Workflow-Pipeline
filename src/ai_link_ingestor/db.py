"""SQLite database setup and write helpers."""

from __future__ import annotations

from contextlib import closing
import sqlite3
from pathlib import Path
from typing import Iterable

LINK_PLATFORMS = (
    "x",
    "github",
    "youtube",
    "arxiv",
    "openai",
    "anthropic",
    "web",
    "pdf",
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_url TEXT NOT NULL,
    normalized_url TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL CHECK (platform IN (
        'x',
        'github',
        'youtube',
        'arxiv',
        'openai',
        'anthropic',
        'web',
        'pdf'
    )),
    domain TEXT NOT NULL,
    source_path TEXT,
    source_line INTEGER,
    first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_links_platform ON links(platform);
CREATE INDEX IF NOT EXISTS idx_links_domain ON links(domain);

CREATE TABLE IF NOT EXISTS link_fetches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    link_id INTEGER NOT NULL UNIQUE,
    final_url TEXT,
    canonical_url TEXT,
    title TEXT,
    main_text TEXT,
    clean_main_text TEXT,
    combined_text TEXT,
    extracted_links_json TEXT NOT NULL DEFAULT '[]',
    linked_contents_json TEXT NOT NULL DEFAULT '[]',
    combined_context TEXT,
    image_urls_json TEXT NOT NULL DEFAULT '[]',
    repo_owner TEXT,
    repo_name TEXT,
    repo_description TEXT,
    x_post_id TEXT,
    x_original_url TEXT,
    x_author TEXT,
    x_created_at TEXT,
    x_media_urls_json TEXT NOT NULL DEFAULT '[]',
    quoted_post_id TEXT,
    quoted_text TEXT,
    quoted_author TEXT,
    quoted_created_at TEXT,
    raw_response_path TEXT,
    raw_html_path TEXT,
    status_code INTEGER,
    fetch_status TEXT NOT NULL CHECK (fetch_status IN ('success', 'failed')),
    error_message TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (link_id) REFERENCES links(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_link_fetches_status ON link_fetches(fetch_status);
CREATE INDEX IF NOT EXISTS idx_link_fetches_fetched_at ON link_fetches(fetched_at);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_link_id INTEGER,
    fetch_id INTEGER,
    parent_document_id INTEGER,
    doc_type TEXT NOT NULL,
    platform TEXT NOT NULL,
    url TEXT,
    canonical_url TEXT,
    title TEXT,
    author TEXT,
    published_at TEXT,
    text_content TEXT NOT NULL,
    summary_text TEXT,
    raw_content_path TEXT,
    quality_status TEXT NOT NULL DEFAULT 'ok',
    quality_notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_link_id) REFERENCES links(id) ON DELETE SET NULL,
    FOREIGN KEY (fetch_id) REFERENCES link_fetches(id) ON DELETE SET NULL,
    FOREIGN KEY (parent_document_id) REFERENCES documents(id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_source_type_url
ON documents(source_link_id, fetch_id, doc_type, url);
CREATE INDEX IF NOT EXISTS idx_documents_platform ON documents(platform);
CREATE INDEX IF NOT EXISTS idx_documents_doc_type ON documents(doc_type);
CREATE INDEX IF NOT EXISTS idx_documents_parent ON documents(parent_document_id);

CREATE TABLE IF NOT EXISTS document_relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_document_id INTEGER NOT NULL,
    to_document_id INTEGER NOT NULL,
    relation_type TEXT NOT NULL,
    anchor_url TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (from_document_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (to_document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_document_relations_unique
ON document_relations(from_document_id, to_document_id, relation_type, anchor_url);
CREATE INDEX IF NOT EXISTS idx_document_relations_from ON document_relations(from_document_id);
CREATE INDEX IF NOT EXISTS idx_document_relations_to ON document_relations(to_document_id);

CREATE TABLE IF NOT EXISTS document_metadata (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    metadata_type TEXT NOT NULL,
    json_data TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_document_metadata_unique
ON document_metadata(document_id, metadata_type);

CREATE TABLE IF NOT EXISTS workflow_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    task_type TEXT NOT NULL,
    workflow_summary TEXT NOT NULL,
    tools_used_json TEXT NOT NULL DEFAULT '[]',
    workflow_steps_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL,
    usefulness_score REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_workflow_entries_document ON workflow_entries(document_id);
CREATE INDEX IF NOT EXISTS idx_workflow_entries_task_type ON workflow_entries(task_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_workflow_entries_document_unique
ON workflow_entries(document_id);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    parent_id INTEGER,
    description TEXT,
    FOREIGN KEY (parent_id) REFERENCES categories(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS document_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    category_id INTEGER NOT NULL,
    confidence REAL NOT NULL,
    is_primary INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (category_id) REFERENCES categories(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_document_categories_unique
ON document_categories(document_id, category_id);
CREATE INDEX IF NOT EXISTS idx_document_categories_document
ON document_categories(document_id);
CREATE INDEX IF NOT EXISTS idx_document_categories_category
ON document_categories(category_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_document_categories_one_primary
ON document_categories(document_id) WHERE is_primary = 1;

CREATE TABLE IF NOT EXISTS document_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL UNIQUE,
    popularity_score REAL NOT NULL,
    feature_score REAL NOT NULL,
    community_score REAL NOT NULL,
    freshness_score REAL NOT NULL,
    workflow_relevance_score REAL NOT NULL,
    overall_score REAL NOT NULL,
    score_notes TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_document_scores_overall
ON document_scores(overall_score DESC);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT
);

CREATE TABLE IF NOT EXISTS document_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    confidence REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_document_tags_unique
ON document_tags(document_id, tag_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_document
ON document_tags(document_id);
CREATE INDEX IF NOT EXISTS idx_document_tags_tag
ON document_tags(tag_id);
"""

MIGRATIONS = {
    "link_fetches": {
        "repo_owner": "TEXT",
        "repo_name": "TEXT",
        "repo_description": "TEXT",
        "clean_main_text": "TEXT",
        "combined_text": "TEXT",
        "extracted_links_json": "TEXT NOT NULL DEFAULT '[]'",
        "linked_contents_json": "TEXT NOT NULL DEFAULT '[]'",
        "combined_context": "TEXT",
        "x_post_id": "TEXT",
        "x_original_url": "TEXT",
        "x_author": "TEXT",
        "x_created_at": "TEXT",
        "x_media_urls_json": "TEXT NOT NULL DEFAULT '[]'",
        "quoted_post_id": "TEXT",
        "quoted_text": "TEXT",
        "quoted_author": "TEXT",
        "quoted_created_at": "TEXT",
        "raw_response_path": "TEXT",
    },
}


def connect(db_path: Path | str) -> sqlite3.Connection:
    """Open a SQLite connection with pragmatic defaults."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | str) -> None:
    """Create or update the database schema."""
    with closing(connect(db_path)) as conn, conn:
        conn.executescript(SCHEMA_SQL)
        _apply_migrations(conn)


def table_names(db_path: Path | str) -> Iterable[str]:
    """Return existing table names. Used by tests and lightweight inspection."""
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        ).fetchall()
    return [row["name"] for row in rows]


def _apply_migrations(conn: sqlite3.Connection) -> None:
    for table_name, columns in MIGRATIONS.items():
        existing_columns = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table_name})")
        }
        for column_name, column_type in columns.items():
            if column_name not in existing_columns:
                conn.execute(
                    f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"
                )
