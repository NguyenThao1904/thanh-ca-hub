# Thánh Ca Hub

The song library of a choir's **physical** sheet music. Every song is a set of A4 sheets in a binder,
and the app's job is to tell you exactly where: **`NL-1.01`** means category *Nhập lễ* (NL),
binder 1, page 01.

- Search by location (`NL-1.01`, `PS-3`), song number, title, composer or first line. Accents are
  optional: `duc me` finds *Đức Mẹ*.
- Filter by category and binder; sort by location, number, title or date; export to Excel.
- Scanned pages (full-screen, zoomable) and PDFs for every song.
- Members can read; admins add, edit and delete songs, categories and users. Every change is recorded.
- **Tạo PowerPoint**: the weekly Thursday or Sunday deck (named after the week, e.g. Thứ Năm 1B MV.pptx, CN 1B MV.pptx, or a name you type)
  built from the week's songs, Đáp ca and Alleluia, with an optional picture on the first slide. A week in
  progress is kept as a draft ("Lưu nháp", also saved on its own). Each song's lyrics are imported once from its old PowerPoint
  file and checked by an admin. Details: [docs/PRESENTATIONS.md](docs/PRESENTATIONS.md).
- Vietnamese and English. Works on phones.

**Stack**: a Python server (FastAPI, SQLAlchemy, SQLite or PostgreSQL) that also serves the web app
(React, TypeScript, Vite, Tailwind CSS). Design notes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 1. Run it on your computer

You need:

- **Python 3.11 or newer**
- **[uv](https://docs.astral.sh/uv/)**, the Python package manager. On Windows (PowerShell):
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`.
  On macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`. Or `pip install uv`.
- **Node.js 20.19+** (22 LTS recommended), only to build the web app.

### Start the server

```bash
cd backend
uv sync                                   # installs Python packages into backend/.venv
uv run thanhca create-admin --username yourname --name "Your Name"   # asks for a password
uv run thanhca seed                       # optional: 36 fictional sample songs to try things
uv run uvicorn thanhca.main:app --reload --port 8000
```

The database (`backend/data/thanhca.db`) and the tables are created automatically.
API documentation: http://localhost:8000/api/docs

### Load the choir's catalogue

The catalogue spreadsheet ("TỔNG DANH MỤC", saved from Excel as **CSV UTF-8**) and a folder of the
old one-song PowerPoint files can be loaded in one go:

```bash
cd backend
uv run thanhca import-catalog "DANH MUC BAI HAT.csv" --lyrics-dir data/song-files --replace --report data/import-report.txt
```

- Rows are grouped by location (`Thư mục.Trang`): a psalm listed once per Mass becomes one song,
  with the Masses (`Dùng trong lễ`) in its notes. Rows whose location cannot be read, holds two
  different songs, or uses an unknown category code are skipped and listed in the report: fix the
  spreadsheet and run the command again without `--replace` to add them.
- Each `.pptx` named after a song's title (`Bai ca bac ai - Minh Tam.pptx`: title, then composer)
  fills that song's presentation lyrics, without the review of the song form: check the songs the
  report lists in the lyrics editor. Songs that already have lyrics are never changed.
- `--replace` first deletes every song, weekly deck and history entry (users and categories stay).
  With SQLite a backup zip is written before anything is deleted.

### Start the web app

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** and sign in with the admin account. Changes to the code reload
automatically; requests to `/api` are forwarded to the Python server on port 8000.

### Or: one server only

Build the web app once, and the Python server serves it too:

```bash
cd frontend && npm install && npm run build
cd ../backend && uv run uvicorn thanhca.main:app --port 8000
```

Open **http://localhost:8000**. This is how it runs in production.

### Without uv

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e .
thanhca create-admin --username yourname --name "Your Name"
uvicorn thanhca.main:app --reload --port 8000
```

---

## 2. Settings

All settings are optional. Copy `backend/.env.example` to `backend/.env`, or set environment
variables (on a hosting platform).

| Setting | Default | Meaning |
|---|---|---|
| `APP_NAME` | `Thánh Ca Hub` | Shown in the browser tab, sign-in page and sidebar |
| `DEFAULT_LOCALE` | `vi` | Language for people who have not chosen one (`vi` or `en`) |
| `TIME_ZONE` | `Asia/Ho_Chi_Minh` | Dates are shown in this time zone |
| `DATA_DIR` | `backend/data` | SQLite database and uploaded files |
| `DATABASE_URL` | empty (SQLite) | PostgreSQL instead: `postgresql://user:password@host:5432/dbname` |
| `STORAGE_BACKEND` | `local` | `local` (files in `DATA_DIR/files`) or `s3` (a bucket, see below) |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PREFIX` | | For `STORAGE_BACKEND=s3`: Cloudflare R2, Backblaze B2, Amazon S3, Google Cloud Storage (HMAC keys), MinIO, Supabase Storage. Keep the bucket private. |
| `SESSION_DAYS` | `30` | People stay signed in this long after their last visit |
| `COOKIE_SECURE` | `auto` | Secure cookies on HTTPS (`auto` needs `--proxy-headers` behind a proxy) |
| `AUTO_MIGRATE` | `true` | Update the database tables when the server starts |

---

## 3. Using the app

| Type in the search box | Finds |
|---|---|
| `NL-1.01`, `nl 1.1`, `NL1.01` | The song at that location |
| `NL-1`, `PS 3` | Every song in that binder |
| `KL` | Every song in that category |
| `dc-3` | `ĐC-3` (Đ can be typed as D) |
| `125` | Song number 125 first, then numbers starting with 125 |
| `duc me`, `dâng lời` | Words in the title, first line, composer or category, with or without accents |

- Press <kbd>/</kbd> to jump to the search box.
- **Admins**: *Add song* opens the form with the next free page in the chosen binder. The location
  preview says whether it is free. Add a PDF and/or photos of the pages (large photos are reduced
  automatically).
- **Users**: people sign in with a username and password. Admins create accounts on the *Users*
  page and share the username and the generated password. There is no public sign-up and no email;
  forgotten passwords are reset by an admin.
- Lost the only admin password? On the server: `uv run thanhca create-admin --username <that username>`
  sets a new one.

---

## 4. Deploy

### Option A: one small server with Docker (recommended)

Any VPS (Hetzner, DigitalOcean, Google Compute Engine e2-micro), a NAS or a computer at the parish:

```bash
git clone <this repository> thanh-ca-hub && cd thanh-ca-hub
docker compose up -d --build
docker compose exec app thanhca create-admin --username yourname --name "Your Name"
```

The app runs on port 8000. The database and files are kept in the Docker volume `data`.
For HTTPS, put a reverse proxy in front; with [Caddy](https://caddyserver.com) the whole config is:

```
songs.your-parish.org {
    reverse_proxy localhost:8000
}
```

Update to a new version: `git pull && docker compose up -d --build` (database changes are applied
automatically).

### Option B: Render (free plan), with Neon and a bucket

Render's free plan builds and runs the Docker image, but has no permanent disk and sleeps after
15 minutes without visitors (the next visit then waits about a minute). So the database goes to
PostgreSQL on Neon and the files to an S3-compatible bucket. All three have free plans.

1. **Database**: create a project on [Neon](https://neon.tech) in the region *AWS Asia Pacific
   (Singapore)* and copy its connection string (`postgresql://...?sslmode=require`) with
   **connection pooling turned off**: the host name must not contain `-pooler`. Database updates
   take a lock that does not work through the pooler.
2. **Files**: create a **private** bucket and a key that can read and write it:
   - [Cloudflare R2](https://developers.cloudflare.com/r2/) (10 GB free, asks for a card): endpoint
     `https://<account id>.r2.cloudflarestorage.com`, region `auto`, an *R2 API token* with
     *Object Read & Write* on the bucket.
   - or [Backblaze B2](https://www.backblaze.com/cloud-storage) (10 GB free): endpoint
     `https://s3.<region>.backblazeb2.com` (shown on the bucket page), region `<region>` (e.g.
     `us-west-004`), an *application key* limited to the bucket.
3. **Your library**: put these settings in `backend/.env.render` (never committed: git and Docker
   ignore `.env.*` files):

   ```ini
   DATABASE_URL=postgresql://...?sslmode=require
   STORAGE_BACKEND=s3
   S3_BUCKET=thanhca
   S3_ENDPOINT_URL=https://...
   S3_REGION=auto
   S3_ACCESS_KEY_ID=...
   S3_SECRET_ACCESS_KEY=...
   ```

   then copy the library there (in `backend/`):

   ```bash
   uv run thanhca copy-data --to .env.render
   ```

   It creates the tables in Neon, uploads every file to the bucket, then copies every user, song,
   weekly deck and history entry with the same ids. People sign in with their usual password. The
   Neon database must be empty; if the copy fails, nothing is kept and you can run it again. The copy
   uses the code in your folder, so deploy that same version: commit and push it first.
   To start from an empty library instead, create the first admin:
   `DATABASE_URL="postgresql://..." uv run thanhca create-admin --username yourname`.
4. **Render**: *New → Blueprint*, then connect the GitHub repository. Render reads
   [render.yaml](render.yaml) (Docker, free plan, Singapore) and asks for the values from
   `.env.render` (change them later in the service's *Environment* tab). The site is at
   `https://<name>.onrender.com`; a custom domain can be added in the service's settings. Every push
   to `main` deploys again, and database changes are applied when the new version starts.

**Google Cloud Run** works the same way. It needs a billing account, and wakes up in seconds rather
than a minute. Do steps 1–3, then deploy from the repository folder:

```bash
gcloud run deploy thanhca --source . --region asia-southeast1 --allow-unauthenticated \
  --set-env-vars "DATABASE_URL=postgresql://...,STORAGE_BACKEND=s3,S3_BUCKET=thanhca,S3_ENDPOINT_URL=https://<account>.r2.cloudflarestorage.com,S3_REGION=auto,S3_ACCESS_KEY_ID=...,S3_SECRET_ACCESS_KEY=..."
```

(Store the secrets in Secret Manager for a long-lived setup.)

### Option C: a Linux server without Docker

Install Python 3.11+, uv and Node.js, build the web app (`npm ci && npm run build` in `frontend/`),
run `uv sync --no-dev` in `backend/`, and start
`uv run uvicorn thanhca.main:app --host 127.0.0.1 --port 8000 --proxy-headers` with systemd behind
Caddy or nginx.

### Backups

- **SQLite + local files** (options A and C): `thanhca backup` writes a zip with a consistent copy of
  the database and all files, safe while the app is running. With Docker:
  `docker compose exec app thanhca backup --output /data/backup-$(date +%F).zip`, then copy it off the
  server. Restore: stop the app and unzip into the data folder.
- **PostgreSQL + bucket** (option B): copy the hosted library into a new folder on your computer.
  The folder is then a complete copy (SQLite database and files) that the app can run on:

  ```bash
  cd backend
  DATA_DIR=data/copy-2026-12-16 uv run thanhca copy-data --from .env.render
  ```

  In PowerShell, set `$env:DATA_DIR = "data/copy-2026-12-16"` first, and `Remove-Item Env:DATA_DIR`
  afterwards. `backend/data` is ignored by git. Run `thanhca backup` with the same `DATA_DIR` to get
  one zip file. Neon also keeps a short history to restore the database from.
- Anyone can also export the whole catalogue to Excel from the library page.

---

## 5. Development

```bash
# backend/
uv run pytest                    # API tests on SQLite
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/thanhca_test uv run pytest   # and on PostgreSQL (wipes that database)
uv run ruff check . && uv run ruff format .

# frontend/
npm run lint
npm run typecheck
npm test
npm run build
```

**Database changes**: edit `backend/thanhca/models.py`, then create a migration with
`uv run alembic revision --autogenerate -m "describe the change"` (in `backend/`), check the
generated file in `thanhca/migrations/versions/`, and commit it. Servers apply it when they start.

**Translations**: all text is in `frontend/src/lib/i18n/messages/vi.ts` and `en.ts` (same keys).
The API returns translation keys for errors; a test checks that each one exists.

### Project layout

```
backend/                Python API and server (package `thanhca`)
  thanhca/routers/      HTTP endpoints
  thanhca/services/     search, songs and files, categories, users, export, copy-data
  thanhca/migrations/   database migrations
  tests/                pytest
frontend/               React web app
  src/pages/            screens
  src/components/       building blocks (song form, viewer, dialogs, ...)
  src/api/              API client
docs/ARCHITECTURE.md    design, database schema, security
Dockerfile              builds the web app and the server into one image
```

### Troubleshooting

| Problem | Fix |
|---|---|
| Web app says *Cannot reach the server* | Start the Python server (port 8000) before `npm run dev`. |
| `Address already in use` | Another program uses the port: `--port 8001` (and `API_URL=http://127.0.0.1:8001 npm run dev`). |
| `database is locked` | Keep the SQLite file on a local disk (not a network drive), or use PostgreSQL. |
| `npm test` fails on Windows with *Cannot read properties of undefined (reading 'config')* | Run it from a terminal opened at `F:\...` (capital drive letter); `npm test` already corrects this. |
| Cannot stay signed in on a plain-HTTP test server | Leave `COOKIE_SECURE=auto` (secure cookies only over HTTPS), not `true`. |
