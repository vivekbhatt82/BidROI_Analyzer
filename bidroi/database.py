"""SQLite persistence for projects, manual inputs, and uploaded RFP files."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any


DEFAULT_DB_PATH = Path(os.environ.get("BIDROI_DB_PATH", Path(__file__).resolve().parent.parent / "bidroi.sqlite3"))


def connect(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    with connect(db_path) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                payload TEXT NOT NULL,
                rfp_filename TEXT,
                rfp_content BLOB,
                rfp_extraction TEXT,
                rfp_ai_extraction TEXT,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(projects)")}
        if "rfp_extraction" not in columns:
            connection.execute("ALTER TABLE projects ADD COLUMN rfp_extraction TEXT")
        if "rfp_ai_extraction" not in columns:
            connection.execute("ALTER TABLE projects ADD COLUMN rfp_ai_extraction TEXT")
        # Additive, per-project/per-RFP review storage. Existing project and extraction
        # rows are untouched; a changed PDF gets its own review record.
        connection.execute(
            """CREATE TABLE IF NOT EXISTS verified_obligations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                rfp_sha256 TEXT NOT NULL,
                extraction_sha256 TEXT NOT NULL,
                review_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(project_id, rfp_sha256)
            )"""
        )


def list_projects(db_path: str | Path = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    initialize_database(db_path)
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, name, updated_at FROM projects ORDER BY updated_at DESC, id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def get_project(project_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    initialize_database(db_path)
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT id, name, payload, rfp_filename, rfp_extraction, rfp_ai_extraction, updated_at FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    if row is None:
        return None
    project = dict(row)
    project["payload"] = json.loads(project["payload"])
    project["rfp_extraction"] = json.loads(project["rfp_extraction"]) if project["rfp_extraction"] else None
    project["rfp_ai_extraction"] = json.loads(project["rfp_ai_extraction"]) if project["rfp_ai_extraction"] else None
    return project


def get_project_pdf(project_id: int, db_path: str | Path = DEFAULT_DB_PATH) -> tuple[str | None, bytes | None]:
    """Load only the stored RFP file when a legacy project needs processing."""
    initialize_database(db_path)
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT rfp_filename, rfp_content FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    if row is None:
        return None, None
    return row["rfp_filename"], row["rfp_content"]


def save_project_ai_extraction(
    project_id: int,
    extraction: dict[str, Any],
    db_path: str | Path = DEFAULT_DB_PATH,
) -> None:
    """Persist Phase 4B output separately from page-level PDF extraction."""
    initialize_database(db_path)
    serialized = json.dumps(extraction, ensure_ascii=False, separators=(",", ":"))
    with connect(db_path) as connection:
        cursor = connection.execute(
            "UPDATE projects SET rfp_ai_extraction = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (serialized, project_id),
        )
        if cursor.rowcount != 1:
            raise ValueError(f"Project {project_id} does not exist.")


def get_verified_obligations(
    project_id: int,
    rfp_sha256: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any] | None:
    """Load the human-reviewed obligation record for one project's exact RFP bytes."""
    initialize_database(db_path)
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT review_json FROM verified_obligations WHERE project_id = ? AND rfp_sha256 = ?",
            (project_id, rfp_sha256),
        ).fetchone()
    return json.loads(row["review_json"]) if row else None


def save_verified_obligations(
    project_id: int,
    rfp_sha256: str,
    review: dict[str, Any],
    db_path: str | Path = DEFAULT_DB_PATH,
) -> None:
    """Persist the verified layer without changing the original AI extraction or finance payload."""
    initialize_database(db_path)
    extraction_sha256 = str(review.get("extraction_sha256", ""))
    if not extraction_sha256:
        raise ValueError("Review record must identify the source extraction.")
    if review.get("rfp_sha256") != rfp_sha256:
        raise ValueError("Review record RFP fingerprint does not match the requested project document.")
    serialized = json.dumps(review, ensure_ascii=False, separators=(",", ":"))
    with connect(db_path) as connection:
        project = connection.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
        if project is None:
            raise ValueError(f"Project {project_id} does not exist.")
        connection.execute(
            """INSERT INTO verified_obligations(project_id, rfp_sha256, extraction_sha256, review_json)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(project_id, rfp_sha256) DO UPDATE SET
                   extraction_sha256 = excluded.extraction_sha256,
                   review_json = excluded.review_json,
                   updated_at = CURRENT_TIMESTAMP""",
            (project_id, rfp_sha256, extraction_sha256, serialized),
        )


def save_project(
    name: str,
    payload: dict[str, Any],
    project_id: int | None = None,
    rfp_filename: str | None = None,
    rfp_content: bytes | None = None,
    rfp_extraction: dict[str, Any] | None = None,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> int:
    initialize_database(db_path)
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    serialized_extraction = (
        json.dumps(rfp_extraction, ensure_ascii=False, separators=(",", ":"))
        if rfp_extraction is not None else None
    )
    with connect(db_path) as connection:
        if project_id is None:
            cursor = connection.execute(
                """INSERT INTO projects(name, payload, rfp_filename, rfp_content, rfp_extraction)
                   VALUES (?, ?, ?, ?, ?)""",
                (name, serialized, rfp_filename, rfp_content, serialized_extraction),
            )
            return int(cursor.lastrowid)
        connection.execute(
            """UPDATE projects SET name = ?, payload = ?,
               rfp_filename = COALESCE(?, rfp_filename),
               rfp_content = COALESCE(?, rfp_content),
               rfp_extraction = COALESCE(?, rfp_extraction),
               rfp_ai_extraction = CASE WHEN ? IS NOT NULL THEN NULL ELSE rfp_ai_extraction END,
               updated_at = CURRENT_TIMESTAMP
               WHERE id = ?""",
            (name, serialized, rfp_filename, rfp_content, serialized_extraction, rfp_content, project_id),
        )
        return project_id
