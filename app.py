"""CampusDock application entry point using the Flask application factory pattern.

Using `create_app()` keeps startup clean, testable, and modular as we add each
role Blueprint (auth, admin, faculty, student) in subsequent phases.
"""

from __future__ import annotations

import os
from flask import Flask, g, jsonify, render_template
from flask_wtf.csrf import CSRFProtect

from config import Config
from modules.auth.decorators import load_current_user, role_home_url
from modules.db import check_db_health, close_db, get_public_stats

csrf = CSRFProtect()


def create_app(config_class: type[Config] = Config) -> Flask:
    """Create, configure, and return a Flask application instance."""
    config_class.validate()

    app = Flask(__name__)
    app.config.from_object(config_class)

    # Enable CSRF protection globally for all state-changing forms/requests
    csrf.init_app(app)

    # Ensure local development upload directory exists when local adapter is active
    if app.config["STORAGE_BACKEND"] == "local":
        os.makedirs(app.config["LOCAL_UPLOAD_DIR"], exist_ok=True)

    # Always close per-request MySQL connections cleanly
    app.teardown_appcontext(close_db)

    # Load logged-in user (and kick deactivated users immediately)
    app.before_request(load_current_user)

    # Share honest app/storage/auth metadata with all templates
    @app.context_processor
    def inject_globals():
        return {
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "storage_status": config_class.storage_status(),
            "current_user": g.get("current_user"),
            "role_home_url": role_home_url,
        }

    # --- Public & System Routes ---
    @app.route("/")
    def index():
        stats = get_public_stats()
        return render_template("landing.html", stats=stats)

    @app.route("/about")
    def about():
        return render_template("about.html")

    @app.route("/status")
    def status():
        db_health = check_db_health()
        return render_template("phase1_status.html", db_health=db_health)

    @app.route("/health")
    def health():
        db_health = check_db_health()
        storage = config_class.storage_status()
        status_code = 200 if db_health["ok"] else 503
        return (
            jsonify(
                {
                    "app": app.config["APP_NAME"],
                    "status": "ok" if db_health["ok"] else "degraded",
                    "csrf_enabled": bool(app.config["WTF_CSRF_ENABLED"]),
                    "storage": storage,
                    "database": db_health,
                }
            ),
            status_code,
        )

    # --- Branded Error Pages ---
    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def file_too_large(_err):
        max_mb = app.config["MAX_CONTENT_LENGTH_MB"]
        from flask import flash, redirect, request, url_for
        flash(f"Upload failed: file exceeds the {max_mb} MB limit.", "danger")
        return redirect(request.referrer or url_for("index"))

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("errors/500.html"), 500

    # --- Role & Feature Blueprints ---
    from modules.admin.routes import admin_bp
    from modules.auth.routes import auth_bp
    from modules.faculty.routes import faculty_bp
    from modules.notes.routes import notes_bp
    from modules.student.routes import student_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(faculty_bp, url_prefix="/faculty")
    app.register_blueprint(student_bp, url_prefix="/student")
    app.register_blueprint(notes_bp, url_prefix="/notes")

    return app


# Expose a top-level `app` instance for WSGI/serverless hosts (e.g., Vercel, Gunicorn)
app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=app.config["DEBUG"],
    )
