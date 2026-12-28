# 🎓 CampusDock
### Smart Cloud-Based Academic Notes Repository
<p align="center">
  <a href="http://127.0.0.1:5000">
    <strong>🚀 OPEN CAMPUSDOCK</strong>
  </a>
</p>

---
<p align="center">
  <strong>Your Campus. Your Knowledge. One Dock.</strong>
</p>

<p align="center">
  A centralized academic resource platform designed to connect students, faculty, and administrators through smarter document management and knowledge sharing.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.x-blue?logo=python" />
  <img src="https://img.shields.io/badge/Flask-Web%20Framework-black?logo=flask" />
  <img src="https://img.shields.io/badge/MySQL-Database-4479A1?logo=mysql" />
  <img src="https://img.shields.io/badge/Storage-Local%20%7C%20Azure-0078D4?logo=microsoftazure" />
  <img src="https://img.shields.io/badge/Status-Active%20Development-success" />
</p>

---

## 🌟 About CampusDock

Finding the right academic notes shouldn't be difficult.

Students often depend on scattered PDFs, messaging groups, shared drives, and unorganized folders to access their study materials. Faculty members also need a structured way to distribute and maintain academic resources.

**CampusDock** solves this problem by providing a centralized platform where academic materials can be uploaded, organized, reviewed, searched, and accessed in one place.

Built with Python, Flask, and MySQL, CampusDock brings students, faculty, and administrators together in a single academic ecosystem.

## ✨ Key Features

### 👨‍🎓 Student Portal
- Explore academic notes by department, semester, and subject.
- Search inside PDF document content.
- Preview PDF documents directly.
- Download approved academic materials.
- Bookmark useful notes.
- Access download history.
- Report inappropriate or incorrect documents.

### 👨‍🏫 Faculty Portal
- Upload academic notes and learning materials.
- Organize documents by department, semester, and subject.
- Manage uploaded documents.
- Publish new document versions.
- Maintain version history.
- Track document performance through analytics.

### 🛡️ Admin Portal
- Manage student and faculty accounts.
- Control role-based access.
- Manage departments and subjects.
- Review and approve uploaded documents.
- Manage document reports.
- Monitor platform activity through analytics.
- View audit logs.

### 🔍 Smart Document Management
- SHA-256 based duplicate document detection.
- Full-text PDF search using PyMuPDF.
- DOCX and PPTX text extraction.
- Document version control.
- File validation and secure upload handling.
- QR code generation for document access.

### 🔐 Security
- Role-Based Access Control (RBAC).
- Secure password hashing.
- CSRF protection.
- Session-based authentication.
- File validation and path traversal protection.
- Protected administrative and faculty routes.

## 🛠️ Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| Flask | Web application framework |
| MySQL | Relational database |
| HTML5 | Page structure |
| CSS3 | User interface styling |
| JavaScript | Frontend interactions |
| PyMuPDF | PDF text extraction |
| Chart.js | Analytics visualizations |
| Azure Blob Storage | Optional cloud file storage |
| Git & GitHub | Version control |

## 🏗️ Application Architecture

```text
                  CAMPUSDOCK
                      |
          +-----------+-----------+
          |           |           |
       Student     Faculty      Admin
        Portal      Portal      Portal
          |           |           |
          +-----------+-----------+
                      |
                Flask Backend
                      |
       +--------------+--------------+
       |              |              |
   Authentication  Notes & Search  Analytics
       |              |              |
       +--------------+--------------+
                      |
                 MySQL Database
                      |
               Storage Adapter
                      |
             +--------+--------+
             |                 |
         Local Storage    Azure Blob
```

## 📂 Project Structure

```text
CampusDock/
│
├── app.py
├── config.py
├── db.py
├── seed.py
│
├── database/
│   └── schema.sql
│
├── modules/
│   ├── auth/
│   ├── admin/
│   ├── faculty/
│   ├── student/
│   ├── notes/
│   ├── search/
│   └── analytics/
│
├── storage/
│   ├── base.py
│   ├── local_adapter.py
│   ├── azure_adapter.py
│   └── factory.py
│
├── templates/
│
├── static/
│   ├── css/
│   ├── js/
│   └── images/
│
├── tests/
│
├── uploads/
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## 🚀 Getting Started

Follow these instructions to run CampusDock locally.

### 1. Clone the Repository

```bash
git clone https://github.com/syedsufiyaan-dot/CampusDock.git
cd CampusDock
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

Activate it on Windows:

```powershell
.\venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a `.env` file using `.env.example` as a reference.

Configure your MySQL connection, Flask secret key, administrator credentials, and storage settings.

Never commit your actual `.env` file or expose database passwords.

### 5. Set Up MySQL

Create the database configured in your environment settings.

Initialize the schema and seed the initial data:

```bash
python seed.py --init-schema
```

### 6. Run the Application

```bash
python app.py
```

Open your browser:

```text
http://127.0.0.1:5000
```

## 🧪 Testing

CampusDock includes automated tests for different application phases and end-to-end workflows.

Run the test scripts individually:

```bash
python tests/test_phase1.py
python tests/test_phase2.py
python tests/test_phase3.py
python tests/test_end_to_end.py
```

Run the Admin user management tests:

```bash
python tests/test_admin_users.py
```

*Note: Run the test scripts from the appropriate project directory and ensure the test database configuration is correct.*

## ☁️ Storage Configuration

CampusDock supports multiple storage backends through a storage adapter architecture.

- **Local Development Storage:** Stores uploaded documents locally during development.
- **Azure Blob Storage:** Supports cloud-based document storage when Azure credentials and configuration are provided.

Azure integration must be configured before using cloud storage in a deployment.

## 🔮 Future Enhancements

- Cloud deployment and production hosting.
- Enhanced academic content recommendations.
- Advanced document discovery and filtering.
- Improved mobile-responsive experience.
- Expanded usage analytics.
- Additional cloud storage capabilities.

## 🎯 Project Objective

The goal of CampusDock is to make academic knowledge more accessible, organized, and manageable by creating a unified digital environment for students, faculty, and educational institutions.

## 👨‍💻 Developer

**Syed Sufiyaan Ahmed**

B.Tech – Computer Science and Engineering (CSE & AIDS)

Project: CampusDock – Smart Cloud-Based Academic Notes Repository

---

<p align="center">
  <strong>CampusDock</strong>
  <br/>
  Your Campus. Your Knowledge. One Dock.
  <br/><br/>
  ⭐ If you find this project interesting, consider giving this repository a star!
</p>
