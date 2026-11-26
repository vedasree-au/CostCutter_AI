# CostCutter AI — Cloud Cost Advisor Agent

A full-stack cloud billing analytics demo built with React + Vite, FastAPI and SQLite.

## Included features

- Long, responsive public landing page with feature overview, workflow, cloud platforms, FAQ and sign-in/sign-up.
- Persistent light/dark theme toggle.
- Email/password registration and login with PBKDF2-SHA256 password hashing and signed session tokens.
- Personal profile (name, phone, designation, department) and company profile (company name, official email, phone, website, industry, size and country).
- System-generated workspace/company ID.
- Dashboard, monthly spend trends and service breakdown.
- CSV billing upload, validation, per-user billing history and CSV export.
- Cost analytics, anomaly indicators, indicative monthly forecast and optimization recommendations.
- Budget management with 80% and 100% utilization notifications.
- Interactive conversational, rule-based advisor for greetings and supported billing questions.
- Monthly history and provider comparison based on imported data.
- Printable report page; use the browser's Print dialog and choose Save as PDF.
- Admin overview endpoint protected by an administrator role.
- Docker Compose files for a local demonstration.

## Important scope and limitations

The application analyzes billing CSV files uploaded by the user. It does **not** connect to live AWS, Azure or Google Cloud accounts, fetch live cloud metrics, shut down resources or change cloud infrastructure. Provider comparison reflects only provider names and costs found in imported records. The advisor is rule-based and data-aware; it is **not** connected to an external LLM. Forecasts and anomaly indicators are estimates, not guaranteed bills. The Admin Panel is restricted to accounts whose `role` is `admin`; normal users cannot promote themselves.

## Requirements

- Python 3.10+ (Python 3.11 recommended)
- Node.js 18+
- npm

## Run on Windows (PowerShell)

Extract the ZIP. Open the extracted `CostCutter-AI` folder in VS Code.

### 1. Backend terminal

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal running. Check `http://127.0.0.1:8000/api/health` and API docs at `http://127.0.0.1:8000/docs`.

### 2. Frontend terminal

Open a second terminal in VS Code:

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://localhost:5173`).

### 3. First-time demo

1. Select **Get started** and create an account. Password must be at least 8 characters.
2. Open **Billing Data** and upload `backend/data/sample_billing.csv`.
3. Explore the Overview, Cost Analytics, Recommendations, AI Advisor, Budget Management, Billing History, Provider Comparison, Reports and Notifications.
4. Add personal and company details under the profile pages.

## Authentication troubleshooting

Both terminals must remain running. If authentication cannot reach the backend:
1. Open `http://127.0.0.1:8000/api/health`.
2. If it does not return `{"status":"ok","service":"CostCutter AI"}`, inspect the backend terminal and start the backend command again.
3. If you change the backend port, set `VITE_API_URL` in `frontend/.env.local` to the matching API base URL, for example `http://127.0.0.1:8001/api`.

The app uses PBKDF2 password hashing and a signed session token implemented with Python standard-library cryptography to avoid common bcrypt/passlib installation issues. The default JWT secret is for local development only; set a strong unique `JWT_SECRET` before deployment.

## CSV format

Required columns: `date`, `service`, `cost`. Optional: `provider` and `usage`. Accepted aliases include `usage_date`, `billing_date`, `service_name`, `product`, `amount`, `unblended_cost`, `cloud_provider` and `usage_quantity`. Dates must be parseable; required values must be present; costs must be finite, numeric and non-negative. Invalid rows reject the entire upload. Repeated files and matching rows in overlapping uploads are not imported twice per account. Maximum upload size is 10 MB. A sample file is in `backend/data/sample_billing.csv`.

Monthly budget utilization and warnings use spending dated in the current calendar month. Dashboard totals and analytics continue to summarize all imported records.

## Data storage and privacy

The local demo stores user accounts and uploaded billing records in `backend/costcutter.db` (SQLite, created when the backend starts). Keep this file safe and make backups. Do not upload real confidential billing or personal information into a public demo deployment without adding appropriate security, access controls, HTTPS, backups and a production database.

## PDF and CSV reports

- **CSV:** use the Export CSV button in Billing Data or Billing History.
- **PDF:** open Reports and choose **Save as PDF**; this uses the browser's print dialog.

## Admin access

The Admin Panel requires `role = 'admin'` in the `users` table. This is intentionally not user-editable from the UI. For a local academic demo, an authorized project administrator may assign the role directly in the SQLite database after creating their account. Never expose role assignment to public users.

## Docker

From the project root:

```bash
docker compose up --build
```

This compose setup is intended for a local demonstration. For deployment, configure a strong secret, persistent database storage, HTTPS, restricted CORS, backups, logging and monitoring.

## API overview

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| POST | `/api/auth/register` | Register |
| POST | `/api/auth/login` | Login |
| GET/PUT | `/api/profile` | Personal profile |
| GET/PUT | `/api/company` | Company profile |
| POST | `/api/billing/upload` | Upload CSV |
| GET | `/api/billing/records` | Billing rows |
| GET | `/api/history` | Monthly billing history |
| GET | `/api/providers` | Imported provider totals |
| GET | `/api/dashboard` | Dashboard metrics |
| GET | `/api/insights` | Anomaly indicators and recommendations |
| GET | `/api/forecast` | Indicative forecast |
| PUT | `/api/budget` | Update budget |
| GET | `/api/notifications` | Budget/workspace notifications |
| POST | `/api/advisor/chat` | Chat with rule-based advisor |
| GET | `/api/admin/overview` | Admin-only overview |

Protected endpoints require `Authorization: Bearer <token>`.

## Project structure

```text
CostCutter-AI/
├── backend/
│   ├── app/                 # FastAPI app, SQLAlchemy models and database
│   ├── data/                # Sample billing CSV
│   └── requirements.txt
├── frontend/
│   ├── src/                 # React application and responsive theme styles
│   ├── package.json
│   └── index.html
├── docker-compose.yml
└── README.md
```


### If some workspace endpoints show 404

After replacing the project, stop old Uvicorn and Vite processes with Ctrl+C and restart both from this extracted project's own `backend` and `frontend` folders. An older Uvicorn process can continue serving outdated API routes even after files on disk have changed. The updated frontend treats extended endpoints as optional and can derive billing history and provider totals from billing records when those endpoints are unavailable. For saving profile/company details, use the matching backend version included in this ZIP.
