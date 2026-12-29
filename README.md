# MathHub – Multi-User Client-Server Subtraction System

A beginner-friendly, full-stack client-server web application built with **HTML5, CSS3, JavaScript (Fetch API)**, **Python Flask**, and **SQLite**.

Students can register, log in securely, perform decimal and negative subtraction calculations through the backend API, and manage their own private calculation history.

---

## Features

- **User Authentication**
  - Registration (`/register`) with full client & server validation and duplicate-email protection.
  - Passwords securely hashed with **Werkzeug** (`generate_password_hash` / `check_password_hash`).
  - Session-based login (`/login`) with session reset on login to prevent session fixation.
  - CSRF-protected logout (`POST /logout`).
- **Subtraction Calculator (`POST /subtract`)**
  - Uses the **Fetch API** to send numbers to Flask without refreshing the page.
  - Uses Python's `Decimal` module for exact decimal subtraction (e.g., `0.3 - 0.1 = 0.2`).
  - Supports integers, decimals, and negative numbers.
  - Rejects empty, non-numeric, boolean, `NaN`, and infinite values with `400 Bad Request`.
- **Private Calculation History (`GET /history`, `DELETE /history/<id>`, `GET /export`)**
  - Stored in `mathhub_multiuser.db` with foreign-key enforcement (`PRAGMA foreign_keys = ON`).
  - **Strict backend isolation**: every query filters by the logged-in student's `user_id`.
  - Live server-side search, one-click **Reuse**, confirmation-guarded **Delete**, and **CSV Export**.
- **Security Controls**
  - CSRF protection (`X-CSRFToken` header for Fetch API, `csrf_token` field for HTML forms) using `hmac.compare_digest`.
  - Parameterized SQL queries across all database operations.
  - `HttpOnly` and `SameSite=Lax` session cookies.
  - Security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`).
  - Safe DOM rendering (`textContent`) to prevent XSS.

---

## Project Structure

```text
├── app.py                   # Flask server, routes, validation, CSRF, SQLite helpers
├── mathhub_multiuser.db     # SQLite database (auto-created on startup; git-ignored)
├── requirements.txt         # Python dependencies (Flask, Werkzeug, gunicorn)
├── Procfile                 # Process command for Gunicorn hosts
├── render.yaml              # Render Blueprint configuration
├── .gitignore               # Excludes caches, secrets, and local DB files
├── templates/
│   ├── base.html            # Shared base layout & CSRF meta tag
│   ├── login.html           # Login page
│   ├── register.html        # Registration page
│   └── dashboard.html       # Student dashboard
└── static/
    ├── css/
    │   └── styles.css       # Responsive stylesheet
    └── js/
        └── dashboard.js     # Fetch API calculator & history manager
```

---

## Database Schema

**`users`**
| Column | Type | Notes |
| --- | --- | --- |
| `user_id` | `INTEGER` | Primary Key (`AUTOINCREMENT`) |
| `name` | `TEXT` | Student's full name |
| `email` | `TEXT` | Unique, case-insensitive (`COLLATE NOCASE`) |
| `password_hash` | `TEXT` | Werkzeug salted password hash |
| `created_at` | `TEXT` | UTC timestamp (`YYYY-MM-DD HH:MM:SS`) |

**`calculations`**
| Column | Type | Notes |
| --- | --- | --- |
| `calculation_id` | `INTEGER` | Primary Key (`AUTOINCREMENT`) |
| `user_id` | `INTEGER` | Foreign Key → `users(user_id)` |
| `num1` | `REAL` | First number (A) |
| `num2` | `REAL` | Second number (B) |
| `result` | `REAL` | Subtraction result (`A - B`) |
| `created_at` | `TEXT` | UTC timestamp (`YYYY-MM-DD HH:MM:SS`) |

---

## Quick Start

1. **Install dependencies** (already installed if Flask & Werkzeug are present):
   ```powershell
   python -m pip install -r requirements.txt
   ```
   *(If `python` points to the Microsoft Store alias on Windows, use your full Python path such as `C:\Users\sandr\AppData\Local\Python\bin\python.exe`.)*

2. **Start the Flask server**:
   ```powershell
   python app.py
   ```

3. **Open in your browser**:
   Visit `http://127.0.0.1:5000`

4. **Optional environment variables**:
   - `SECRET_KEY`: Set a strong secret key in production so sessions survive restarts.
   - `DATABASE_PATH`: Custom path to the SQLite database file (defaults to `./mathhub_multiuser.db`).
   - `PORT`: Change the server port (default: `5000`).
   - `FLASK_ENV=production`: Enables `SESSION_COOKIE_SECURE=True` and reverse-proxy support (`ProxyFix`).
   - `FLASK_DEBUG=1`: Enables Flask debug mode during local development.

---

## Deploying to Render

This repository is preconfigured with `render.yaml`, `Procfile`, `gunicorn`, and a `/health` endpoint.

1. Push this repository to **GitHub** (or GitLab / Bitbucket):
   ```powershell
   git remote add origin https://github.com/<your-username>/<your-repo>.git
   git branch -M main
   git push -u origin main
   ```
2. Sign in to [Render](https://dashboard.render.com/) and click **New + → Blueprint**.
3. Connect your GitHub repository. Render detects `render.yaml`, installs dependencies, generates a secure `SECRET_KEY`, and deploys MathHub with Gunicorn.
4. Once live, open the generated `https://*.onrender.com` URL.

> **Important note on SQLite persistence:** Render's **Free** plan uses an ephemeral filesystem, so registered accounts and calculation history are reset whenever the service spins down or redeploys. For persistent storage, switch the service plan to **Starter** in Render, uncomment the `disk` block and `DATABASE_PATH` environment variable in `render.yaml`, and redeploy.
