"""Streamlit control panel — same VM as the bot (no Vercel required)."""

from __future__ import annotations

import os
import time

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


@st.fragment(run_every=5)
def live_panel() -> None:
    status = fetch_status()
    if status.get("error"):
        st.error(f"Cannot reach bot API at `{API_URL}`: {status['error']}")
        st.info("Start the bot (`python -m bot.main` or `docker compose up`). API listens on port 8765.")
        return

    mode = str(status.get("mode") or "unknown").upper()
    online = bool(status.get("bot_running"))
    words = int(status.get("claimed_words") or 0)
    limit = int(status.get("word_limit") or 20000)
    progress = min(1.0, words / limit) if limit else 0.0

    c1, c2, c3 = st.columns(3)
    c1.metric("Mode", mode)
    c2.metric("Claimed words", f"{words:,} / {limit:,}")
    c3.metric("Worker", "Online" if online else "Starting…")

    st.progress(progress, text=f"{int(progress * 100)}% toward processing threshold")

    st.subheader("Controls")
    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("Claiming", use_container_width=True, type="primary"):
            ok, msg = post_mode("claiming")
            (st.success if ok else st.error)(msg)
    with b2:
        if st.button("Processing", use_container_width=True):
            ok, msg = post_mode("processing")
            (st.success if ok else st.error)(msg)
    with b3:
        if st.button("Refresh now", use_container_width=True):
            st.rerun(scope="fragment")

    st.subheader("Portal")
    st.text(status.get("page_url") or "—")
    st.caption(f"Updated: {status.get('updated_at', '—')}")

    st.subheader("Recent logs")
    logs = status.get("recent_logs") or []
    st.code("\n".join(logs) if logs else "(no logs yet)", language="text")


live_panel()

if not API_TOKEN:
    st.warning("Set CONTROL_API_TOKEN in production so only you can change modes.")