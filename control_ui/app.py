"""Streamlit control panel — same VM as the bot (no Vercel required)."""

from __future__ import annotations

import os
from datetime import datetime, timezone

import requests
import streamlit as st

API_URL = os.getenv("BOT_API_URL", "http://127.0.0.1:8765").rstrip("/")
API_TOKEN = os.getenv("CONTROL_API_TOKEN", "").strip()

st.set_page_config(page_title="ATMS Autopilot", page_icon="🤖", layout="wide")

st.markdown(
    """
    <style>
      .stApp { background: linear-gradient(180deg, #0b1018 0%, #111a26 100%); }
      h1 { letter-spacing: -0.02em; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("ATMS Autopilot")
st.caption("Claim · process · switch mode — worker runs on your VM, not your PC.")


def _headers() -> dict[str, str]:
    if not API_TOKEN:
        return {}
    return {"Authorization": f"Bearer {API_TOKEN}"}


def fetch_status() -> dict:
    try:
        res = requests.get(f"{API_URL}/api/status", timeout=8)
        res.raise_for_status()
        return res.json()
    except Exception as exc:
        return {"error": str(exc)}


def post_mode(mode: str) -> tuple[bool, str]:
    try:
        res = requests.post(
            f"{API_URL}/api/mode",
            json={"mode": mode},
            headers=_headers(),
            timeout=8,
        )
        if res.status_code == 401:
            return False, "Unauthorized — set CONTROL_API_TOKEN on bot and dashboard."
        if res.status_code >= 400:
            return False, res.text[:200]
        return True, res.json().get("mode", mode)
    except Exception as exc:
        return False, str(exc)


def post_refresh() -> tuple[bool, str]:
    try:
        res = requests.post(
            f"{API_URL}/api/refresh",
            headers=_headers(),
            timeout=8,
        )
        if res.status_code == 401:
            return False, "Unauthorized — set CONTROL_API_TOKEN on bot and dashboard."
        if res.status_code >= 400:
            return False, res.text[:200]
        data = res.json()
        return True, f"Portal refresh queued ({data.get('request_id', 'accepted')})."
    except Exception as exc:
        return False, str(exc)


def _status_age_seconds(updated_at: str) -> int | None:
    try:
        timestamp = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - timestamp).total_seconds()))
    except (AttributeError, TypeError, ValueError):
        return None


@st.fragment(run_every=5)
def live_panel() -> None:
    status = fetch_status()
    if status.get("error"):
        st.error(f"Cannot reach bot API at `{API_URL}`: {status['error']}")
        st.info("Start the bot (`python -m bot.main` or `docker compose up`). API listens on port 8765.")
        return

    mode = str(status.get("mode") or "unknown").upper()
    state = str(status.get("state") or "unknown").lower()
    age = _status_age_seconds(str(status.get("updated_at") or ""))
    stale = age is not None and age > 15
    if state == "auth_required":
        worker_label = "Auth required"
    elif stale:
        worker_label = f"Stale ({age}s ago)"
    elif bool(status.get("bot_running")):
        worker_label = "Online"
    else:
        worker_label = "Starting…"
    words = int(status.get("claimed_words") or 0)
    limit = int(status.get("word_limit") or 20000)
    progress = min(1.0, words / limit) if limit else 0.0

    c1, c2, c3 = st.columns(3)
    c1.metric("Mode", mode)
    c2.metric("Claimed words", f"{words:,} / {limit:,}")
    c3.metric("Worker", worker_label)

    st.progress(progress, text=f"{int(progress * 100)}% toward processing threshold")

    if status.get("last_error"):
        st.error(str(status["last_error"]))

    st.subheader("Controls")
    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("Claiming", key="mode_claiming", type="primary"):
            ok, msg = post_mode("claiming")
            (st.success if ok else st.error)(msg)
    with b2:
        if st.button("Processing", key="mode_processing"):
            ok, msg = post_mode("processing")
            (st.success if ok else st.error)(msg)
    with b3:
        if st.button("Refresh dashboard", key="refresh_dashboard"):
            st.rerun(scope="fragment")
    with b4:
        if st.button("Refresh portal", key="refresh_portal"):
            ok, msg = post_refresh()
            (st.success if ok else st.error)(msg)

    st.subheader("Portal")
    st.text(status.get("page_url") or "—")
    st.caption(f"Updated: {status.get('updated_at', '—')}")

    st.subheader("Recent logs")
    logs = status.get("recent_logs") or []
    st.code("\n".join(logs) if logs else "(no logs yet)", language="text")


live_panel()

if not API_TOKEN:
    st.warning("Set CONTROL_API_TOKEN in production to protect mode and portal refresh controls.")
