import sqlite3

from bidroi.database import get_project, get_project_pdf, initialize_database, save_project


def test_pdf_page_extraction_and_original_are_persisted(tmp_path):
    database = tmp_path / "projects.db"
    initialize_database(database)
    page_results = {
        "filename": "rfp.pdf",
        "page_count": 1,
        "status": "extracted",
        "pages": [{"page_number": 1, "text": "Payment schedule", "tables": []}],
    }
    project_id = save_project(
        "Storage test",
        {"project": {"name": "Storage test"}},
        rfp_filename="rfp.pdf",
        rfp_content=b"%PDF-test",
        rfp_extraction=page_results,
        db_path=database,
    )

    project = get_project(project_id, database)
    filename, content = get_project_pdf(project_id, database)

    assert project["rfp_extraction"]["pages"][0]["page_number"] == 1
    assert project["rfp_extraction"]["pages"][0]["text"] == "Payment schedule"
    assert filename == "rfp.pdf"
    assert content == b"%PDF-test"


def test_existing_database_schema_migrates_without_losing_projects(tmp_path):
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                payload TEXT NOT NULL,
                rfp_filename TEXT,
                rfp_content BLOB,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        connection.execute(
            "INSERT INTO projects(name,payload,rfp_filename,rfp_content) VALUES (?,?,?,?)",
            ("Legacy project", "{}", "legacy.pdf", b"%PDF-old"),
        )

    initialize_database(database)
    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(projects)")}

    project = get_project(1, database)
    assert "rfp_extraction" in columns
    assert project["name"] == "Legacy project"
    assert project["rfp_extraction"] is None
