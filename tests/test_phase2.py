"""Phase 2 smoke test suite for CampusDock Brand UI & Public Pages.

Run from the project root with the virtual environment active:
    python tests/test_phase2.py
"""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402


def test_public_pages() -> None:
    app = create_app(Config)
    client = app.test_client()

    # 1. Landing Page
    r_home = client.get("/")
    assert r_home.status_code == 200
    html = r_home.get_data(as_text=True)
    assert "Every Academic Resource." in html
    assert "One Smart Destination." in html
    assert "Discover, organize and access verified academic resources" in html
    assert "Explore Library" in html
    assert "Get Started" in html
    assert "campusdock-logo.svg" in html
    assert "hero-dock.svg" in html
    assert "campusdock.css" in html
    assert "How CampusDock Works" in html
    assert "SHA-256 Duplicate Detection" in html
    assert "Local Dev Storage" in html or "Azure Blob Storage" in html
    # Confirm we never present hardcoded fake student counts when DB is offline
    assert "10,000+" not in html
    print("[PASS] GET / renders CampusDock landing page with hero, features, and honest stats.")

    # 2. About Page
    r_about = client.get("/about")
    assert r_about.status_code == 200
    about_html = r_about.get_data(as_text=True)
    assert "Modular 4-Layer Design" in about_html
    assert "Transparent Cloud Storage Adapter" in about_html
    print("[PASS] GET /about renders architecture & storage transparency page.")

    # 3. Live System Status Page
    r_status = client.get("/status")
    assert r_status.status_code == 200
    assert "System Status &amp; Health" in r_status.get_data(as_text=True)
    print("[PASS] GET /status renders live diagnostics inside base layout.")

    # 4. Health JSON endpoint
    r_health = client.get("/health")
    assert r_health.status_code in {200, 503}
    assert r_health.get_json()["app"] == "CampusDock"
    print(f"[PASS] GET /health returned HTTP {r_health.status_code}.")

    # 5. Branded 404 page
    r_404 = client.get("/this-page-does-not-exist")
    assert r_404.status_code == 404
    assert "Page Not Found" in r_404.get_data(as_text=True)
    assert "CampusDock" in r_404.get_data(as_text=True)
    print("[PASS] Unknown route returns custom branded 404 page.")


def test_static_assets() -> None:
    app = create_app(Config)
    client = app.test_client()
    assets = [
        "/static/css/campusdock.css",
        "/static/js/campusdock.js",
        "/static/icons/campusdock-logo.svg",
        "/static/images/hero-dock.svg",
    ]
    for path in assets:
        resp = client.get(path)
        assert resp.status_code == 200, f"Asset failed: {path} -> {resp.status_code}"
        assert len(resp.get_data()) > 100, f"Asset unexpectedly empty: {path}"
    print(f"[PASS] All {len(assets)} static assets served cleanly (HTTP 200).")


def main() -> None:
    test_public_pages()
    test_static_assets()
    print("\nALL PHASE 2 TESTS PASSED.")


if __name__ == "__main__":
    main()
