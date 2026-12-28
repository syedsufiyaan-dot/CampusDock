-- =====================================================================
-- CampusDock - Smart Cloud-Based Academic Notes Repository
-- MySQL 8.0+ Relational Database Schema (10 Core Tables)
--
-- Storage principle:
--   * Structured metadata, SHA-256 hashes, extracted PDF text, and logs
--     live in MySQL.
--   * Actual PDF/PPT/PPTX/DOCX binaries live in Azure Blob Storage
--     (or the local dev uploads/ adapter during development).
-- =====================================================================

CREATE DATABASE IF NOT EXISTS campusdock
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE campusdock;

-- 1. Academic Departments
CREATE TABLE IF NOT EXISTS departments (
    id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    code        VARCHAR(16) NOT NULL,
    name        VARCHAR(120) NOT NULL,
    description VARCHAR(255) NULL,
    is_active   TINYINT(1) NOT NULL DEFAULT 1,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_departments_code UNIQUE (code),
    CONSTRAINT uq_departments_name UNIQUE (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Academic Semesters
CREATE TABLE IF NOT EXISTS semesters (
    id              INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    semester_number TINYINT UNSIGNED NOT NULL,
    label           VARCHAR(40) NOT NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_semesters_number UNIQUE (semester_number),
    CONSTRAINT uq_semesters_label UNIQUE (label),
    CONSTRAINT chk_semester_number CHECK (semester_number BETWEEN 1 AND 8)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Users (Admin, Faculty, Student)
CREATE TABLE IF NOT EXISTS users (
    id                  INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    full_name           VARCHAR(120) NOT NULL,
    email               VARCHAR(160) NOT NULL,
    password_hash       VARCHAR(255) NOT NULL,
    role                ENUM('admin', 'faculty', 'student') NOT NULL DEFAULT 'student',
    department_id       INT UNSIGNED NULL,
    semester_id         INT UNSIGNED NULL,
    employee_or_roll_no VARCHAR(40) NULL,
    is_active           TINYINT(1) NOT NULL DEFAULT 1,
    created_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT fk_users_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT fk_users_semester FOREIGN KEY (semester_id)
        REFERENCES semesters(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_users_role_active (role, is_active),
    INDEX idx_users_department (department_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Subjects (linked to Department & Semester)
CREATE TABLE IF NOT EXISTS subjects (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    code          VARCHAR(24) NOT NULL,
    name          VARCHAR(140) NOT NULL,
    department_id INT UNSIGNED NOT NULL,
    semester_id   INT UNSIGNED NOT NULL,
    description   VARCHAR(255) NULL,
    is_active     TINYINT(1) NOT NULL DEFAULT 1,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_subjects_code UNIQUE (code),
    CONSTRAINT uq_subjects_dept_sem_name UNIQUE (department_id, semester_id, name),
    CONSTRAINT fk_subjects_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_subjects_semester FOREIGN KEY (semester_id)
        REFERENCES semesters(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_subjects_lookup (department_id, semester_id, is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Notes (master document record & verification workflow state)
CREATE TABLE IF NOT EXISTS notes (
    id                     INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    title                  VARCHAR(200) NOT NULL,
    description            TEXT NULL,
    tags                   VARCHAR(255) NULL,
    department_id          INT UNSIGNED NOT NULL,
    semester_id            INT UNSIGNED NOT NULL,
    subject_id             INT UNSIGNED NOT NULL,
    uploaded_by            INT UNSIGNED NOT NULL,
    current_version_number VARCHAR(16) NOT NULL DEFAULT '1.0',
    current_version_id     INT UNSIGNED NULL,
    approval_status        ENUM('pending', 'approved', 'rejected') NOT NULL DEFAULT 'pending',
    reviewed_by            INT UNSIGNED NULL,
    reviewed_at            DATETIME NULL,
    rejection_reason       TEXT NULL,
    view_count             INT UNSIGNED NOT NULL DEFAULT 0,
    download_count         INT UNSIGNED NOT NULL DEFAULT 0,
    is_active              TINYINT(1) NOT NULL DEFAULT 1,
    created_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_notes_department FOREIGN KEY (department_id)
        REFERENCES departments(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_notes_semester FOREIGN KEY (semester_id)
        REFERENCES semesters(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_notes_subject FOREIGN KEY (subject_id)
        REFERENCES subjects(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_notes_uploader FOREIGN KEY (uploaded_by)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_notes_reviewer FOREIGN KEY (reviewed_by)
        REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_notes_filters (department_id, semester_id, subject_id, approval_status, is_active),
    INDEX idx_notes_status (approval_status, is_active, created_at),
    INDEX idx_notes_uploader (uploaded_by),
    INDEX idx_notes_downloads (download_count),
    FULLTEXT INDEX ft_notes_meta (title, description, tags)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. Note Versions (preserves v1.0, v2.0, ..., SHA-256 hash & extracted PDF text)
CREATE TABLE IF NOT EXISTS note_versions (
    id                INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    note_id           INT UNSIGNED NOT NULL,
    version_number    VARCHAR(16) NOT NULL,
    version_seq       INT UNSIGNED NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    stored_filename   VARCHAR(255) NOT NULL,
    file_extension    VARCHAR(12) NOT NULL,
    mime_type         VARCHAR(120) NOT NULL,
    file_size_bytes   BIGINT UNSIGNED NOT NULL,
    sha256_hash       CHAR(64) NOT NULL,
    storage_backend   ENUM('local', 'azure') NOT NULL DEFAULT 'local',
    storage_key       VARCHAR(512) NOT NULL,
    page_count        INT UNSIGNED NULL,
    extracted_text    LONGTEXT NULL,
    change_summary    VARCHAR(255) NULL,
    uploaded_by       INT UNSIGNED NOT NULL,
    created_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_note_versions_sha256 UNIQUE (sha256_hash),
    CONSTRAINT uq_note_versions_seq UNIQUE (note_id, version_seq),
    CONSTRAINT fk_versions_note FOREIGN KEY (note_id)
        REFERENCES notes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_versions_uploader FOREIGN KEY (uploaded_by)
        REFERENCES users(id) ON DELETE RESTRICT ON UPDATE CASCADE,
    INDEX idx_versions_note (note_id, version_seq),
    INDEX idx_versions_backend (storage_backend),
    FULLTEXT INDEX ft_versions_extracted_text (extracted_text)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Link notes.current_version_id -> note_versions.id (added after both tables exist)
ALTER TABLE notes
    ADD CONSTRAINT fk_notes_current_version FOREIGN KEY (current_version_id)
        REFERENCES note_versions(id) ON DELETE SET NULL ON UPDATE CASCADE;

-- 7. Downloads (analytics & student download history)
CREATE TABLE IF NOT EXISTS downloads (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    note_id       INT UNSIGNED NOT NULL,
    version_id    INT UNSIGNED NOT NULL,
    user_id       INT UNSIGNED NOT NULL,
    downloaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_downloads_note FOREIGN KEY (note_id)
        REFERENCES notes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_downloads_version FOREIGN KEY (version_id)
        REFERENCES note_versions(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_downloads_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    INDEX idx_downloads_note (note_id, downloaded_at),
    INDEX idx_downloads_user (user_id, downloaded_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. Bookmarks (student favourite notes)
CREATE TABLE IF NOT EXISTS bookmarks (
    id         INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id    INT UNSIGNED NOT NULL,
    note_id    INT UNSIGNED NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_bookmarks_user_note UNIQUE (user_id, note_id),
    CONSTRAINT fk_bookmarks_user FOREIGN KEY (user_id)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_bookmarks_note FOREIGN KEY (note_id)
        REFERENCES notes(id) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. Document Reports (students flag incorrect/outdated notes)
CREATE TABLE IF NOT EXISTS document_reports (
    id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    note_id     INT UNSIGNED NOT NULL,
    reported_by INT UNSIGNED NOT NULL,
    reason      ENUM('outdated', 'incorrect', 'broken_file', 'wrong_subject', 'other') NOT NULL,
    details     TEXT NOT NULL,
    status      ENUM('open', 'resolved', 'dismissed') NOT NULL DEFAULT 'open',
    resolved_by INT UNSIGNED NULL,
    resolved_at DATETIME NULL,
    admin_note  VARCHAR(255) NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_reports_note FOREIGN KEY (note_id)
        REFERENCES notes(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_reports_reporter FOREIGN KEY (reported_by)
        REFERENCES users(id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_reports_resolver FOREIGN KEY (resolved_by)
        REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_reports_status (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 10. Audit Logs (security, admin approvals, uploads, unauthorized attempts)
CREATE TABLE IF NOT EXISTS audit_logs (
    id            INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    actor_user_id INT UNSIGNED NULL,
    actor_role    VARCHAR(20) NULL,
    action        VARCHAR(80) NOT NULL,
    entity_type   VARCHAR(50) NULL,
    entity_id     INT UNSIGNED NULL,
    details       TEXT NULL,
    ip_address    VARCHAR(45) NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audit_actor FOREIGN KEY (actor_user_id)
        REFERENCES users(id) ON DELETE SET NULL ON UPDATE CASCADE,
    INDEX idx_audit_action (action),
    INDEX idx_audit_created (created_at),
    INDEX idx_audit_actor (actor_user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
