# PRINTYZ — guidance for Claude Code

## שפה / Language
- כל ההודעות וההסברים למשתמש — **רק בעברית**.
- קוד, מזהים, שמות קבצים, פקודות והודעות commit נשארים **באנגלית**.

- Clicker spec: `docs/SPEC.md` (the user's requirements, Hebrew; section numbers 1–55 are referenced in
  code/docs — the file itself is not in the repo). Architecture + status per spec section: `docs/ARCHITECTURE.md`.
  Website guide (run, deploy, email, payment): `docs/WEBSITE.md`. Adding a generator: `docs/GENERATORS.md`.
- Run tests: `.venv/bin/python -m pytest -q`. On the user's Windows machine the venv lives outside OneDrive:
  `$env:LOCALAPPDATA\PRINTYZ\ClickerV2\.venv` (Python 3.13; 3.14 unsupported by OCP).
- Build a sample: `python -m printyz_clicker build --text "שלום" --out out`.
- Run the website locally: see `docs/WEBSITE.md` (`uvicorn printyz_web.app:app --port 8000`,
  `PRINTYZ_EMAIL_BACKEND=console`).

## Repository map
This repo is the whole site printyz.co.il plus the desktop clicker studio. Both use ONE geometry engine.

| Path | What |
|---|---|
| `src/printyz_clicker/` | Geometry engine (build123d/OCC + manifold3d) and the desktop studio |
| `  config/mechanical.py` | All mechanical values (MEASURED / VERIFY) — developer-only |
| `  model/project.py`, `layout/engine.py` | Name-clicker data model and layout (single source of truth) |
| `  geometry/` | `builder.py` (name clicker → `BuildResult`), `shape_clicker.py`, `lettering.py`, `symbols.py`, `body.py`, `keycap.py` |
| `  text/engine.py` | Text → keys, RTL / LTR |
| `  validation/checks.py` | Engineering checks on the real geometry |
| `  render/preview.py`, `export/` | PNG previews; STL / STEP / 3MF / Bambu 3MF / `.printyz-order` |
| `  ui/` | Desktop studio (PySide6) — name clicker only |
| `src/printyz_web/` | Website (FastAPI + Jinja2, plain JS, three.js) |
| `  app.py` | Routes: pages, configurator API, orders, admin |
| `  generators/` | Registry of generators (one entry per designed product): order file, label, colours, menu |
| `  engine.py`, `shape.py` | Per-product server logic (sanitize → build → preview / order file), run in a process pool |
| `  pricing.py`, `palette.py`, `notify.py`, `settings.py`, `db.py` | Prices, colours, email / WhatsApp, env settings, SQLite |
| `  templates/`, `static/js/` | Pages; `viewer.js` (shared 3D viewer), `ui.js` (shared helpers), one JS file per generator |
| `tests/` | `test_geometry.py`, `test_shape.py`, `test_web.py` … (slow tests build real CAD) |
| `deploy/`, `Dockerfile` | Server deployment (Hetzner, Docker + Caddy) — do not touch without an explicit request |
| `customer/` | Desktop customer installer |

## Non-negotiable rules
1. One data model (`model/project.py`) and one layout engine (`layout/engine.py`). Preview and
   export consume the same `BuildResult`; never compute positions/counts twice. The same holds for every
   generator: the website preview, the order file and the Bambu export are built from the same result.
2. A feature is done only when it changes the REAL geometry and a test proves it
   (e.g. grooved body has less volume than smooth). Never fake a feature in the preview.
3. Mechanical values live in `config/mechanical.py` (developer-only). Values marked VERIFY
   are unconfirmed; never change MEASURED values (e.g. plate hole 13.90) without a physical test.
4. Never truncate a name or text silently; too much text is reported as an error (max 10 keys, etc.).
5. Every printable part must pass validation (valid solid, watertight mesh).
6. Look at the rendered PNGs (`render/preview.py`) after geometry changes.
7. Everything from the browser is untrusted: each generator sanitises its input against the shop policy
   (stock colours, allowed fonts, limits) on the server.

## Working rules
- One branch per feature (when the environment assigns a branch, use that one). Never commit to `main` directly.
- Tests must pass (`pytest -q`) before every commit. Add tests with every feature.
- Do not edit `deploy/`, `.env*` or `Dockerfile` unless the user explicitly asks.
- Never deploy to the server, run `docker compose` on it, or push to `main` without the user's approval.
  Deployment is manual, by the user.
- No secrets in code or in chat; settings come from environment variables (`settings.py`).
- New generators follow `docs/GENERATORS.md`; keep shared code shared (viewer, ui helpers, orders, admin).
- Work in stages. At the end of every stage (and of the whole job) give the user, in Hebrew:
  1. a checklist of what to test themselves and how;
  2. screenshots of what changed on the site (Playwright, desktop + mobile);
  3. a sample model file to download and open in the slicer (Bambu Studio 3MF).
  Then STOP: do not start the next stage until the user confirms they checked.
