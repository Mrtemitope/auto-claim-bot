# Deploy ATMS Autopilot (dashboard + 24/7 bot)

## Recommended path (simpler): Streamlit + one VM

Use **`control_ui/`** (Streamlit) instead of Next.js/Vercel when you want one deployment:

| Piece | Where |
| --- | --- |
| Bot + Playwright + API `:8765` | Docker service `bot` |
| Streamlit UI `:8501` | Docker service `dashboard` |
| Public HTTPS | Cloudflare Tunnel → `http://localhost:8501` |

```bash
# On the VM, after cloning repo and filling .env (include CONTROL_API_TOKEN)
docker compose up -d --build
cloudflared tunnel --url http://localhost:8501   # quick tunnel URL for your phone
```

Local UI test (bot running on your PC):

**Windows (PowerShell)** — two terminals:

```powershell
# Terminal 1 — worker + API on :8765
pip install -r requirements.txt
python -m bot.main

# Terminal 2 — UI on :8501
pip install -r control_ui/requirements.txt
.\scripts\run-streamlit.ps1
```

(`set BOT_API_URL=...` is CMD syntax; in PowerShell use `$env:BOT_API_URL = "http://127.0.0.1:8765"`.)

Keep **`dashboard/`** (Next.js) only if you still want a separate Vercel-hosted UI.

---

## Architecture (important)

| Piece | What it does | Where it can run |
| --- | --- | --- |
| **Python bot** (`python -m bot.main`) | Playwright browser, login, claim, MTPE/QA | **Always-on server** (VM) |
| **Control API** (port `8765`) | Mode switch + status for the UI | Same VM as the bot |
| **Next.js dashboard** (`dashboard/`) | Web UI | **Vercel** (free) or your PC |

**Vercel cannot run this bot.** Serverless hosts cannot keep a Chromium session logged into ATMS 24/7.  
The dashboard is only the remote control panel; the worker must run elsewhere.

### Recommended free 24/7 stack

1. **[Oracle Cloud “Always Free” VM](https://www.oracle.com/cloud/free/)** (Ampere A1, 24GB RAM) — runs Docker 24/7 at $0 if you stay in free limits.
2. **[Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)** (free) — exposes `https://bot-api.yourdomain.com` to the control API without opening firewall ports.
3. **[Vercel](https://vercel.com)** (free hobby) — hosts the Next.js dashboard.

Alternatives: a home machine + tunnel (PC must stay on), or low-cost VPS (~$4/mo) if Oracle signup is difficult.

---

## 1. Bot on a VM (Docker)

On the VM, clone the repo and create `.env` (same secrets as today: ATMS login, DeepL, xAI, Telegram).

Add control-plane settings:

```env
CONTROL_PORT=8765
CONTROL_API_TOKEN=your-long-random-secret
CONTROL_CORS_ORIGIN=https://your-dashboard.vercel.app
```

Build and run:

```bash
docker build -t atms-autopilot .
docker run -d --name atms-bot --restart unless-stopped \
  --env-file .env \
  -v atms-logs:/app/logs \
  -v atms-browser:/app/data/browser \
  -p 8765:8765 \
  atms-autopilot
```

- Browser profile persists in `atms-browser` (fewer logins).
- Logs: `logs/bot.log` inside the volume.
- Status: `logs/bot_status.json`.

### Cloudflare Tunnel (API HTTPS)

On the VM, after installing `cloudflared`:

```bash
cloudflared tunnel --url http://127.0.0.1:8765
```

Use the generated `https://….trycloudflare.com` URL as `NEXT_PUBLIC_BOT_API_URL`, or attach a custom hostname in the Cloudflare dashboard.

---

## 2. Dashboard on Vercel

```bash
cd dashboard
npm install
npm run build
```

In Vercel → Project → Settings → Environment variables:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_BOT_API_URL` | `https://bot-api.yourdomain.com` (tunnel or VM URL) |
| `NEXT_PUBLIC_CONTROL_TOKEN` | Same as `CONTROL_API_TOKEN` on the bot |

Deploy: connect the Git repo, set root directory to **`dashboard`**, deploy.

---

## 3. Local try (PC + UI)

Terminal 1 — bot (already does claiming/processing loop):

```bash
pip install -r requirements.txt
python -m bot.main
```

Terminal 2 — dashboard:

```bash
cd dashboard
cp .env.example .env.local
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The UI polls `http://127.0.0.1:8765/api/status` every 4s.

---

## Autopilot behaviour

- Default mode: **claiming** (Job Offers).
- When claimed words ≥ 20,000 → auto **processing** (Current Jobs).
- When the job queue is empty → auto **claiming** again.
- You can override mode anytime from the dashboard (writes `logs/bot_mode.json`).

---

## Security

- Set **`CONTROL_API_TOKEN`** in production; the dashboard sends `Authorization: Bearer …` for mode changes and portal refresh commands.
- Do not commit `.env` or tokens.
- ATMS credentials live only on the worker VM.

---

## What I cannot do from this repo alone

- Create your Oracle/Vercel/Cloudflare accounts or click “Deploy” for you.
- Guarantee Amazon allows automation (follow your contract and portal rules).

If you want help with a specific host (Oracle vs Fly vs Railway), say which one you signed up for and we can narrow the steps.
