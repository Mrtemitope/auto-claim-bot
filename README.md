# ATMS Japanese → Chinese MTPE Operator

A desktop operator for Amazon ATMS that takes a Japanese job already on **Current Jobs**, drafts Simplified Chinese with DeepL, repairs the Web Editor against live QA, and clicks **Complete** only after the QA table is clean.

You watch it from Telegram. The browser does the clicking.

## What the buyer is paying for

This is not a script that pastes one translation and hopes. One pass over a job does the work a reviewer expects:

1. Opens the next individual job in the Web Editor.
2. Reads every Japanese segment.
3. Translates Japanese → Simplified Chinese with DeepL.
4. Types the draft into the target cells, including segments the portal has locked.
5. Clicks **Run QA**.
6. Reads each live QA row. Groq sees the source, the current Chinese, the error, and the matching rule from `guidelines.json`.
7. Fills a real correction, or clicks the **i** column when the row should be ignored, then **Hide ignored**.
8. Confirms every segment.
9. Runs QA again after confirm.
10. Clicks **i** once more and runs QA until the error table is empty.
11. Clicks **Complete** on that job’s row.
12. Sends the result to Telegram and moves to the next job.

A session stops after **5 jobs**, closes the browser, and starts again. That cap is in `bot/main.py` so one run cannot walk the whole queue unattended.

## What you see when it is working

On the machine:

```text
Processing job: ...
Extracted 4 segments.
Filled 4/4 segments.
Running QA check...
Clicked the i column on QA row 1.
Running final QA after confirm...
QA table has no error rows.
Completed job: ...
Session complete. Completed 3, skipped 2.
```

On Telegram, one message per job:

```text
Job log
Job: <file name and language pair>
Segments: 4
QA: passed
Status: completed
```

Then a session total: **Completed** and **Skipped**. A skipped job was left uncompleted on purpose: empty editor, a fill that did not stick, QA still dirty, or Complete refused.

## The claim button

The program that is running today **does not claim new offers**.

`bot/main.py` logs in, opens **Current Jobs**, and works jobs that already have an **Open** button. It never calls `claim_loop`. That is why the console never prints `Starting claim loop` and Telegram never says `Job claimed successfully`.

You know a job was finished when the console prints `Completed job:` and Telegram says `Status: completed`. You know the pass is over when Telegram says `Jobs pass finished`.

`bot/claimer.py` still contains the old offer watcher (`check_and_claim`, `claim_loop`) and `login`. Only `login` is used. Turning the watcher back on is a separate product decision: it would sit on the offers page and click **Claim**, which is not what the live operator does.

## What you need

| Item | Why |
| --- | --- |
| Windows PC with a screen, or a Linux server | Chromium has to render the ATMS portal. A phone cannot host that browser. |
| Python 3.12 | The language the bot runs in. |
| An ATMS login | The same account that can see Current Jobs. |
| DeepL API key | Japanese → Chinese drafts. |
| Groq API key | QA corrections. The model in code is `qwen/qwen3.6-27b`. |
| Telegram bot token and chat id | Startup, each job, session totals, and errors. |

Language pair in code is **JA → ZH** (Simplified Chinese). Guidelines live in `bot/translator/guidelines.json`.

## Set up on Windows

In a terminal at the project folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
copy .env.example .env
```

Fill `.env` with your own login, DeepL key, Groq key, and Telegram values. Leave `HEADLESS=false` on a PC you can see. The portal was proven in a normal Chromium window. A hidden browser is for a server, not for the first install.

Start it:

```powershell
python -m bot.main
```

Or double-click `StartBot.bat`. Stop it with Ctrl+C in that window.

`.env`, `logs/`, and `data/` stay on the machine. They are listed in `.gitignore`. Do not commit them.

## Move it to another PC

1. Install [Git](https://git-scm.com) and Python 3.12.
2. Clone the repository (commands are at the bottom of this file).
3. Repeat the Windows setup above.
4. Copy your `.env` onto that PC by hand. It is not in GitHub.
5. Run `python -m bot.main` or `StartBot.bat`.

The other PC needs its own screen if `HEADLESS=false`. Telegram on your phone is how you watch it from anywhere else.

## Docker

Docker is the way to run the same code on a Linux PC or a VPS without installing Python by hand. The image is Playwright’s official Python image, pinned to the same Playwright version as `requirements.txt`.

On that machine, with Docker installed and your `.env` sitting next to `docker-compose.yml`:

```bash
docker compose up -d --build
docker compose logs -f
```

Stop it:

```bash
docker compose down
```

The container forces `HEADLESS=true` because a container has no desktop. Logs and the browser profile are kept in `./logs` and `./data` on the host. If the portal comes up blank in headless mode, run the Windows setup with `HEADLESS=false` on a machine that has a screen. That is the setup that has already completed live jobs.

## Samsung S23 Ultra

The S23 Ultra is the **dashboard**, not the worker.

Playwright drives desktop Chromium. Android, including Samsung DeX and Termux, cannot run this bot as an app. There is no APK in this repository, and building one would not give you the ATMS editor.

Use the phone like this:

- Install Telegram and open the same chat id that is in `.env`. Startup, each completed or skipped job, session totals, and errors arrive there.
- Leave `python -m bot.main` or the Docker container running on a PC or a small Linux server.
- If you want to see the browser itself, install Chrome Remote Desktop or the Microsoft Remote Desktop app and connect to that PC. The clicking still happens on the PC.

## Deploy it so the PC can sleep

Pick one host that stays on.

**Windows workstation you already trust.** `HEADLESS=false`, `StartBot.bat`, Telegram on the phone. This is the proven path.

**Linux VPS** (a small Ubuntu box). Install Docker, copy the project and your `.env`, then:

```bash
docker compose up -d --build
```

`restart: unless-stopped` brings it back after a reboot. Follow it with `docker compose logs -f`. You should get `Bot started and running 24/7!` in Telegram within a minute of a healthy start. If login fails, Telegram says `Login failed` and the bot waits 30 seconds, then tries again. If a pass completes nothing, it waits 5 minutes before opening the browser again.

Do not deploy the `.env` file to a shared server you do not control. Those keys claim nothing by themselves, but they are your ATMS password and your paid API keys.

## Push this repository

Remote already set: `https://github.com/mr-temitope/auto-claim-bot.git` on `main`.

In Visual Studio, open **View → Terminal** (PowerShell) and run:

```powershell
cd C:\Users\HomePC\Documents\Projects\auto-claim-bot
git status
git add README.md .env.example .dockerignore Dockerfile docker-compose.yml StartBot.bat requirements.txt bot tests
git commit -m "Document the MTPE operator and ship a portable Docker run."
git push origin main
```

Check `git status` before `git add`. If a listed file shows secrets, leave it out. `.env` is ignored. If `git push` asks you to sign in, use GitHub’s browser login. Do not use `--force`.

## Layout

```text
bot/main.py                         session loop, 5-job cap
bot/browser.py                      normal Chromium window
bot/claimer.py                      login, plus the unused offer watcher
bot/translator/job_processor.py     open a job, complete it, return to the list
bot/translator/segment_processor.py extract, fill, confirm
bot/translator/qa_automation.py     Run QA, ignore column, Hide ignored
bot/translator/ai_engine.py         DeepL and Groq
bot/translator/guidelines.json      rules sent with QA errors
```

## Terms

You need the right to use the ATMS account, DeepL, and Groq under your own agreements. This tool types into that account the way an operator would. You are responsible for the translations it submits and for the platform rules on automated access.
