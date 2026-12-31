# ATMS Japanese → Chinese MTPE Operator

A 24/7 operator for Amazon ATMS: it **claims** work on Job Offers, **post-edits** Japanese → Simplified Chinese in the Web Editor with DeepL, clears portal QA with Groq-assisted fixes, and clicks **Complete** when the QA table is clean. When the claimed weighted-word total hits a threshold, it processes the whole Current Jobs queue, then goes back to claiming.

You watch it from Telegram and the Streamlit dashboard. The browser does the clicking.

## Components at a glance

| Piece | Role |
| --- | --- |
| **bot** (`python -m bot.main`) | Playwright worker: claim loop, MTPE processing, file logging |
| **Control API** (`bot/control_server.py`, port **8765**) | Status and mode for the dashboard (`GET /health`, `GET /api/status`, `GET`/`POST /api/mode`) |
| **Streamlit UI** (`control_ui/`, port **8501**) | Mode buttons, word progress, live log tail |
| **DeepL** | JA → ZH drafts for ordinary MTPE jobs |
| **Groq** | MTPE portal QA corrections (when the row is a real error) |
| **xAI Grok** (`grok-4.3`) | Review-first scoring drafts (`python -m bot.scoring`) |
| **Telegram** | Startup, claims, per-job results, session totals, errors |

Shared mode state: `logs/bot_mode.json` via `bot/mode_manager.py`. Live snapshot for the UI: `logs/bot_status.json` via `bot/runtime_status.py`.

## What the buyer is paying for

This is not a script that pastes one translation and hopes. The live loop in `bot/main.py` (`unified_24_7_loop`) alternates **claiming** and **processing**:

**Claiming** — sits on the Job Offers page (`config.TARGET_URL`), watches for **Claim**, claims jobs, and reads **weighted claimed words** from the portal (`bot/claimer.py` → `get_actual_claimed_words_from_portal`). Default switch point: **20,000** words (`WORD_LIMIT` in `bot/main.py`). There is **no** “five jobs per session” cap anymore.

**Processing** — when weighted words reach that threshold (or you force processing mode), opens **Current Jobs**, works **every** job with an **Open** button until the queue is empty, then returns to claiming.

For each **ordinary MTPE** job, one pass does what a reviewer expects:

1. Opens the job in the Web Editor (direct TWE navigation where possible).
2. Reads every Japanese segment.
3. Translates JA → ZH (Simplified) with DeepL.
4. Fills target cells; locked segments that already hold acceptable text count as success.
5. Opens the QA panel and clicks **Run QA**.
6. For each QA row: clicks the row so the editor focuses the **real** segment (not the QA line number).
7. Runs a **deterministic false-positive filter** first (`bot/translator/qa_automation.py`): if a “missing = …” terminology flag names a Japanese term that is **not** in that segment’s source, the row is auto-ignored with **no** model call.
8. Sends real errors to **Groq** with rules from `bot/translator/guidelines.json`; the model returns **IGNORE** or a corrected Chinese line. The prompt forbids stripping markdown (`##`, `**`), HTML (`<br>`), URLs, numbers, or spacing.
9. Applies corrections, clicks **i** to ignore where appropriate, **Hide ignored**, confirms every segment, re-runs QA after confirm, and only then clicks **Complete**.
10. Notifies Telegram and moves to the next job.

**Scoring jobs** (detected by `bot/translator/job_kind.py`) are skipped by the main loop. Run `python -m bot.scoring` to snapshot the job, draft a review sheet, and apply only the rows you approve. See [docs/SCORING.md](docs/SCORING.md).

## Mode switching (three ways)

| How | What happens |
| --- | --- |
| **Automatic** | Claiming while weighted words &lt; 20k; switch to processing at threshold; after the queue is empty, back to claiming (`_return_to_claiming_loop`). |
| **Keyboard** | In the console running `python -m bot.main`: **M** + Enter toggles claiming/processing (`mode_switcher_thread`); **Q** + Enter quits. |
| **Dashboard / API** | Streamlit (`control_ui/app.py`) or `POST /api/mode` on the control API; both call `set_mode()` in `bot/mode_manager.py`. |

Logging: `_configure_file_logging()` in `bot/main.py` writes `logs/bot.log` (10 MB rotation, 7-day retention). The dashboard tails that file via `/api/status`.

## What you see when it is working

On the worker:

```text
🔧 Current bot mode: CLAIMING
📊 Current claimed words: 8420 / 20000
✅ Claimed 1200 words. Total: 9620/20000
...
🔧 Current bot mode: PROCESSING
Processing job: ...
Extracted 9 segments.
Filled 9/9 segments.
Running QA check...
   QA row 1 → editor segment 1
Clicked the i column on QA row 1.
Completed job: ...
🔄 Queue cleared. Auto-switching to CLAIMING...
```

On Telegram, one message per job (and claim/session events as configured in `bot/notifier.py` and `bot/translator/notifier.py`).

A **skipped** job is left uncompleted on purpose: empty editor, fill failure, QA still dirty, or Complete refused.

## The claim button

The bot **does** claim new offers. In claiming mode it polls Job Offers and runs `check_and_claim` from `bot/claimer.py`. Weighted totals come from the portal, not a local guess.

You know claiming is active when the console shows claimed word counts rising. You know processing is active when it opens Current Jobs and prints `Processing job:`. You know a job finished when you see `Completed job:` and Telegram shows `Status: completed`. When the queue is empty, you should see the switch back to claiming.

## Control API and dashboard (local)

With `python -m bot.main` running, the control API listens on **8765** (`bot/control_server.py`):

- `GET /health`
- `GET /api/status` — mode, words, URL, `bot_running`, recent log lines
- `GET /api/mode`
- `POST /api/mode` with JSON `{"mode":"claiming"}` or `processing`
- `POST /api/refresh` — queue a portal refresh for the worker's next safe loop boundary

Optional auth: set `CONTROL_API_TOKEN`; send `Authorization: Bearer <token>` or header `X-Control-Token`. CORS: `CONTROL_CORS_ORIGIN`.

Streamlit UI (`control_ui/`): mode, progress bar toward 20k, worker state, Claiming / Processing, dashboard refresh, portal refresh, and log tail. The worker reports stale heartbeats and authentication-required state instead of presenting old status as online. Local run:

```powershell
pip install -r control_ui/requirements.txt
.\scripts\run-streamlit.ps1
```

Open **http://localhost:8501** (bot must already be running on 8765).

## What you need

| Item | Why |
| --- | --- |
| Windows PC with a screen, or a Linux VPS | Chromium must render ATMS. A phone cannot run Playwright. |
| Python 3.12 | Local development. |
| ATMS login | Job Offers + Current Jobs. |
| DeepL API key | JA → ZH MTPE drafts. |
| Groq API key | MTPE QA corrections. |
| xAI API key | Scoring jobs (Grok). |
| Telegram bot token and chat id | Alerts (recommended). |

Language pair: **JA → ZH** (Simplified Chinese). Guidelines: `bot/translator/guidelines.json`.

The browser is **normal Chromium** (`bot/browser.py`) with a persistent profile — not stealth / fingerprint spoofing (those patches broke the portal React app).

## Set up on Windows

In a terminal at the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

Create `.env` in the project root (see Configuration). Use `HEADLESS=false` on a PC you can see for first-time login debugging.

Start the worker:

```powershell
python -m bot.main
```

Wait for `Dashboard control API listening on http://0.0.0.0:8765`.

Optional second terminal: `.\scripts\run-streamlit.ps1` for the dashboard.

Or use `StartBot.bat` if you use that wrapper. Stop the worker with Ctrl+C (or **Q** + Enter in its console).

`.env`, `logs/`, and `data/` stay on the machine. They are in `.gitignore`. Do not commit them.

## Move it to another PC

1. Install [Git](https://git-scm.com) and Python 3.12.
2. Clone the repository.
3. Repeat the Windows setup above.
4. Copy your `.env` by hand (not in Git).
5. Run `python -m bot.main` (and Streamlit if you want the UI).

The other PC needs a screen if `HEADLESS=false`. Your phone can use Telegram and the dashboard URL once the worker runs on a server — it does not run the bot itself.

## Configuration (`.env`)

| Variable | Purpose |
| --- | --- |
| `LOGIN_URL`, `BOT_USERNAME`, `BOT_PASSWORD` | ATMS login |
| `TARGET_URL` | Job Offers page |
| `DEEPL_API_KEY` | DeepL |
| `GROQ_API_KEY` | Groq (MTPE QA) |
| `XAI_API_KEY`, `XAI_MODEL` | xAI (scoring; default model `grok-4.3`) |
| `SCORING_*` | Scoring options, see `docs/SCORING.md` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram |
| `HEADLESS` | `true` on servers/Docker |
| `CONTROL_PORT` | API port (default `8765`) |
| `CONTROL_API_TOKEN` | Secures `POST /api/mode` when set |
| `CONTROL_CORS_ORIGIN` | CORS for the API |
| `BOT_API_URL` | Used by the dashboard container (`http://bot:8765` in Compose) |
| `USER_DATA_DIR`, `LOG_DIR` | Browser profile and logs (defaults under `data/`, `logs/`) |
| `CHECK_INTERVAL`, `QA_SEGMENT_LOAD_MS`, etc. | Tuning (see `bot/config.py`) |

Weighted word threshold: **20,000** — constant `WORD_LIMIT` in `bot/main.py` (not an env var unless you change the code).

## Docker

Docker runs the same stack on Linux without a local Python install. Images use Playwright’s official Python base, pinned to match `requirements.txt`.

`docker-compose.yml` defines **two** services:

- **bot** — worker + control API on **8765** (not published to the host; only reachable inside the Compose network).
- **dashboard** — Streamlit on **8501**. On the server, bind it to **127.0.0.1:8501** so it is not exposed to the whole internet (adjust the `ports` mapping to `127.0.0.1:8501:8501` in your deployment).

```bash
docker compose up -d --build
docker compose logs -f bot
```

Stop:

```bash
docker compose down
```

`HEADLESS=true` in the container. Persist `./logs` and `./data` on the host. If headless login fails, debug once on Windows with `HEADLESS=false`.

Full VPS + tunnel steps: `docs/DEPLOY.md`.

## Samsung S23 Ultra

The S23 Ultra is a **viewer and controller**, not the worker.

Playwright needs desktop Chromium. Android (DeX, Termux) cannot run this bot. There is no APK here.

Use the phone like this:

- **Telegram** — same chat id as in `.env`.
- **Streamlit dashboard** — open the HTTPS URL from your **Cloudflare Tunnel** (see below). Switch claiming/processing from the browser.
- The worker stays on a PC or VPS. Remote desktop to that machine is optional if you want to see Chromium itself.

## Deploy it so the PC can sleep

Recommended: a small **Hetzner Cloud** VPS (e.g. **CPX22**: 2 vCPU, 4 GB RAM, **Ubuntu 24.04**) or equivalent. **Oracle Always Free** is an alternative but often unreliable for new signups.

On the VPS:

1. Install Docker.
2. Clone the repo; place `.env` with ATMS credentials, DeepL, Groq, xAI, Telegram, `HEADLESS=true`, `CONTROL_API_TOKEN`, and related control vars.
3. `docker compose up -d --build`
4. Install **cloudflared** and run a tunnel to the dashboard only:

```bash
cloudflared tunnel --url http://localhost:8501
```

Use the printed `https://….trycloudflare.com` (or a named tunnel + your domain) on your phone. **No firewall ports** need to be open for the bot API; **8765** stays internal to Docker.

`restart: unless-stopped` in Compose survives reboots. Watch `docker compose logs -f bot`. Telegram should report startup and errors (e.g. login retry).

Do not put `.env` on a machine you do not trust — it holds your ATMS password and API keys.

A Windows box you already use remains a valid worker (`HEADLESS=false`, Telegram + local Streamlit) if you do not want a VPS yet.

## Push this repository

Remote: `https://github.com/mr-temitope/auto-claim-bot.git` on `main`.

```powershell
git status
git add …
git commit -m "…"
git push origin main
```

Never commit `.env`, `logs/`, or `data/`. Do not use `git push --force` on `main` unless you mean to.

## Layout

```text
bot/main.py                          unified 24/7 loop, mode switch, file logging
bot/browser.py                       normal Chromium, persistent context
bot/claimer.py                       login, claim, portal word-count scrape
bot/control_server.py                aiohttp API :8765
bot/runtime_status.py                bot_status.json + log tail
bot/mode_manager.py                  bot_mode.json get/set
bot/config.py                        env loading
bot/notifier.py                      core Telegram
bot/translator/ai_engine.py          DeepL + Groq/xAI
bot/translator/guidelines.json       MTPE rules for QA
bot/translator/guidelines_manager.py
bot/translator/job_processor.py      open job, complete, list nav
bot/translator/job_kind.py           MTPE vs scoring classification
bot/scoring/                         review-first scoring workflow (xAI)
bot/translator/segment_processor.py  extract, fill, confirm, locked tolerance
bot/translator/qa_automation.py      Run QA, false-positive filter, Groq fix
bot/translator/notifier.py           per-job Telegram + session summary
control_ui/app.py                    Streamlit dashboard
control_ui/Dockerfile
control_ui/requirements.txt
docker-compose.yml                   bot + dashboard services
Dockerfile                           bot worker image
docs/DEPLOY.md                       extended deploy notes
docs/SCORING.md                      scoring workflow
scripts/run-streamlit.ps1            local UI helper (Windows)
app.py                               legacy Tk launcher (optional)
```

## Terms

You need the right to use the ATMS account, DeepL, Groq, xAI, and Telegram under your own agreements. This tool operates your translator account the way an operator would: claiming work, post-editing, and submitting completions. You are responsible for translation quality, compliance with Amazon’s platform rules, and any policy on automated or assisted access.
