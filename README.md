# CampusDock — Smart Cloud-Based Academic Notes Repository

> **Your Campus. Your Knowledge. One Dock.**

CampusDock is a commercial-grade EdTech SaaS academic resource repository built with **Python (Flask)**, **MySQL**, **Microsoft Azure Blob Storage** (with an explicit local dev storage adapter), **PyMuPDF**, **SHA-256**, **Bootstrap 5**, and **Chart.js**.

---

## Build Status — All 8 Phases Complete

- [x] **Phase 1:** Modular Flask factory, config, MySQL 10-table schema, DB helper, seed script
- [x] **Phase 2:** Brand identity, custom SVG logo (cap + document + cloud), CSS design system, Landing & About pages
- [x] **Phase 3:** Auth, Student registration, CSRF protection, server-side RBAC, Open Redirect guard, Audit logs
- [x] **Phase 4:** Storage Adapter (`local` + `azure`), SHA-256 duplicate detection, PyMuPDF PDF extraction, QR code generator
- [x] **Phase 5:** Admin portal (users, departments/semesters, subjects, approvals, reports, analytics, audit logs)
- [x] **Phase 6:** Faculty portal (upload, metadata edit, version control `v1.0 → v2.0`, history, upload analytics)
- [x] **Phase 7:** Student portal (dashboard, explore & inside-PDF search, inline PDF preview, protected download, bookmarks, history, report flow)
- [x] **Phase 8:** Chart.js analytics & full automated end-to-end verification

---

## Quick Start (Windows PowerShell)

```powershell
cd C:\Users\Majid\Desktop\CampusDock
.\venv\Scripts\Activate.ps1
python seed.py --init-schema   # first time only
python app.py
```

Open `http://127.0.0.1:5000`.

Default seeded Admin credentials come from `.env`:
- `SEED_ADMIN_EMAIL` (default: `admin@campusdock.edu`)
- `SEED_ADMIN_PASSWORD` (default: `ChangeMe@2026` — change before deploying!)

---

## Switching from Local Dev Storage to Microsoft Azure Blob Storage

CampusDock **never** pretends files are in Azure when running locally. Every page shows the active backend badge (`Local Dev Storage` vs `Azure Blob Storage`).

To enable real Azure Blob Storage:
1. Create a Storage Account in the Azure Portal.
2. Create a **private** Blob container named `campusdock-notes`.
3. Copy the Connection String from **Access keys**.
4. Update `.env`:
   ```env
   STORAGE_BACKEND=azure
   AZURE_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=https;..."
   AZURE_STORAGE_CONTAINER_NAME=campusdock-notes
   AZURE_SAS_EXPIRY_MINUTES=15
   ```
5. Restart `python app.py`. Previously uploaded local files stay readable because `note_versions.storage_backend` tracks where every individual version lives.

---

## Running Automated Verification

```powershell
python tests/test_phase1.py
python tests/test_phase2.py
python tests/test_phase3.py
python tests/test_end_to_end.py
```
