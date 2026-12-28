"""Phase 1 smoke test suite for CampusDock.

Run from the project root with the virtual environment active:
    python tests/test_phase1.py
"""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402


EXPECTED_TABLES = {
    "departments",
    "semesters",
    "users",
    "subjects",
    "notes",
    "note_versions",
    "downloads",
    "bookmarks",
    "document_reports",
    "audit_logs",
}


def test_required_imports() -> None:
    import azure.storage.blob  # noqa: F401
    import pymupdf  # PyMuPDF 2.x (replaces deprecated `fitz` alias)  # noqa: F401
    import flask_wtf  # noqa: F401
    import mysql.connector  # noqa: F401
    import qrcode  # noqa: F401
    from werkzeug.security import check_password_hash, generate_password_hash

    hashed = generate_password_hash("TestPass@123")
    assert check_password_hash(hashed, "TestPass@123")
    assert not check_password_hash(hashed, "WrongPass")
    print("[PASS] All required libraries import & Werkzeug hashing works.")


def test_schema_sql_tables() -> None:
    schema_sql = (ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    for table in EXPECTED_TABLES:
        needle = f"CREATE TABLE IF NOT EXISTS {table}"
        assert needle in schema_sql, f"Missing table definition: {table}"
    print(f"[PASS] database/schema.sql defines all {len(EXPECTED_TABLES)} required tables.")


def test_flask_factory_and_routes() -> None:
    app = create_app(Config)
    assert app.config["WTF_CSRF_ENABLED"] is True
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["STORAGE_BACKEND"] in {"local", "azure"}

    client = app.test_client()

    # Status page renders without crashing (even when MySQL is not installed yet)
    res_home = client.get("/")
    assert res_home.status_code == 200
    body = res_home.get_data(as_text=True)
    assert "CampusDock" in body
    assert "Local Dev Storage" in body or "Azure Blob Storage" in body
    print("[PASS] GET / renders Phase 1 status page cleanly (HTTP 200).")

    # Health JSON reports honest live status
    res_health = client.get("/health")
    assert res_health.status_code in {200, 503}
    data = res_health.get_json()
    assert data["app"] == "CampusDock"
    assert data["csrf_enabled"] is True
    assert data["storage"]["backend"] == Config.STORAGE_BACKEND
    assert isinstance(data["database"]["ok"], bool)
    print(
        f"[PASS] GET /health returned HTTP {res_health.status_code} "
        f"(storage={data['storage']['backend']}, db_ok={data['database']['ok']})."
    )


def main() -> None:
    test_required_imports()
    test_schema_sql_tables()
    test_flask_factory_and_routes()
    print("\nALL PHASE 1 SMOKE TESTS PASSED.")


if __name__ == "__main__":
    main()
