# SmartTransit Deployment Guide (Firebase Hosting + Cloud Run & Render)

Firebase Analytics (`smarttransit-dc135`) is integrated into [`templates/base.html`](templates/base.html) and fails gracefully offline.

> **Important Architecture Note:** Firebase Hosting serves static assets only; it cannot execute Python Flask (`app.py`) directly. To host the full SmartTransit Flask application behind your Firebase domain (`smarttransit-dc135.web.app`), deploy the Flask backend to **Google Cloud Run** and route traffic via `firebase.json` (already configured). Alternatively, deploy directly to **Render** using `render.yaml`.

---

## Option 1: Firebase Hosting + Google Cloud Run (`smarttransit-dc135`)

Pre-configured files:
- [`Dockerfile`](Dockerfile) & [`.dockerignore`](.dockerignore)
- [`firebase.json`](firebase.json) & [`.firebaserc`](.firebaserc) (`project: smarttransit-dc135`, Cloud Run service: `smarttransit-web`, region: `asia-south1`)
- [`firebase_public/.gitkeep`](firebase_public/.gitkeep)

### Steps
1. **Install & Authenticate CLIs** (Google Cloud CLI + Firebase CLI):
   ```powershell
   npm.cmd install -g firebase-tools
   gcloud auth login
   gcloud config set project smarttransit-dc135
   firebase login
   ```
2. **Enable Required GCP APIs** (Cloud Run, Cloud Build, Artifact Registry):
   ```powershell
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
   ```
3. **Deploy Flask Backend to Cloud Run**:
   ```powershell
   gcloud run deploy smarttransit-web `
     --source . `
     --region asia-south1 `
     --allow-unauthenticated `
     --set-env-vars SMARTTRANSIT_SECRET_KEY=<generate-strong-secret>
   ```
4. **Deploy Firebase Hosting Rewrites**:
   ```powershell
   firebase deploy --only hosting
   ```
   Your app will be served at `https://smarttransit-dc135.web.app`.

> **Persistence Warning for Cloud Run:** Cloud Run container filesystems (`/app/data`, `/app/backups`) are ephemeral across container restarts/redeployments. For durable production storage on Cloud Run, mount Cloud Storage FUSE or migrate to Cloud SQL (PostgreSQL) per [`POSTGRES_MIGRATION.md`](POSTGRES_MIGRATION.md).

---

## Option 2: Render Deployment (Python Web Service)

Pre-configured file: [`render.yaml`](render.yaml)

- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`
- **Environment Variables:**
  - `SMARTTRANSIT_SECRET_KEY` (strong random secret)
  - `SMARTTRANSIT_DB=/var/data/smarttransit.db` (if Persistent Disk is mounted at `/var/data`)
  - `SMARTTRANSIT_BACKUP_DIR=/var/data/backups`
