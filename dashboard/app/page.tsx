"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

type BotStatus = {
  mode: "claiming" | "processing";
  claimed_words: number;
  word_limit: number;
  page_url?: string;
  bot_running?: boolean;
  state?: string;
  last_error?: string;
  last_command?: string;
  command_status?: string;
  updated_at?: string;
  recent_logs?: string[];
};

const API_BASE = process.env.NEXT_PUBLIC_BOT_API_URL?.replace(/\/$/, "") || "";
const API_TOKEN = process.env.NEXT_PUBLIC_CONTROL_TOKEN || "";

function statusAgeSeconds(updatedAt?: string): number | null {
  if (!updatedAt) return null;
  const timestamp = Date.parse(updatedAt);
  if (Number.isNaN(timestamp)) return null;
  return Math.max(0, Math.floor((Date.now() - timestamp) / 1000));
}

export default function HomePage() {
  const [status, setStatus] = useState<BotStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const fetchStatus = useCallback(async () => {
    if (!API_BASE) {
      setError("Set NEXT_PUBLIC_BOT_API_URL to your bot control API (see docs/DEPLOY.md).");
      return;
    }
    try {
      const res = await fetch(`${API_BASE}/api/status`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as BotStatus;
      setStatus(data);
      setError(null);
    } catch (e) {
      setError("Cannot reach the bot API. Is the worker running and the URL correct?");
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
    const id = setInterval(fetchStatus, 4000);
    return () => clearInterval(id);
  }, [fetchStatus]);

  const setMode = async (mode: "claiming" | "processing") => {
    if (!API_BASE) return;
    setBusy(true);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (API_TOKEN) headers.Authorization = `Bearer ${API_TOKEN}`;
      const res = await fetch(`${API_BASE}/api/mode`, {
        method: "POST",
        headers,
        body: JSON.stringify({ mode }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchStatus();
    } catch {
      setError("Failed to change mode. Check CONTROL_API_TOKEN on server and dashboard.");
    } finally {
      setBusy(false);
    }
  };

  const refreshPortal = async () => {
    if (!API_BASE) return;
    setBusy(true);
    try {
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (API_TOKEN) headers.Authorization = `Bearer ${API_TOKEN}`;
      const res = await fetch(`${API_BASE}/api/refresh`, {
        method: "POST",
        headers,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await fetchStatus();
    } catch {
      setError("Failed to queue a portal refresh. Check CONTROL_API_TOKEN and the worker API.");
    } finally {
      setBusy(false);
    }
  };

  const progress = useMemo(() => {
    if (!status?.word_limit) return 0;
    return Math.min(100, Math.round((status.claimed_words / status.word_limit) * 100));
  }, [status]);

  const mode = status?.mode ?? "claiming";
  const heartbeatAge = statusAgeSeconds(status?.updated_at);
  const stale = heartbeatAge !== null && heartbeatAge > 15;
  const online = Boolean(status?.bot_running) && !stale;
  const statusLabel = status?.state === "auth_required"
    ? "Auth required"
    : stale
      ? `Stale (${heartbeatAge}s ago)`
      : online
        ? (mode === "claiming" ? "Claiming" : "Processing")
        : "Offline";

  return (
    <main>
      <h1>ATMS Autopilot</h1>
      <p className="subtitle">Claim jobs, process MTPE, and switch modes from anywhere.</p>

      {error && <div className="banner error">{error}</div>}
      {status?.last_error && <div className="banner error">{status.last_error}</div>}
      {!API_BASE && (
        <div className="banner">
          Local dev: create <code>dashboard/.env.local</code> with{" "}
          <code>NEXT_PUBLIC_BOT_API_URL=http://127.0.0.1:8765</code>
        </div>
      )}

      <MotionCard>
        <div className="grid">
          <div className="card">
            <label>Status</label>
            <span className={`pill ${online ? mode : "offline"}`}>
              {statusLabel}
            </span>
          </div>
          <div className="card">
            <label>Claimed words</label>
            <strong>
              {status?.claimed_words ?? "—"} / {status?.word_limit ?? 20000}
            </strong>
            <div className="progress">
              <span style={{ width: `${progress}%` }} />
            </div>
          </div>
          <div className="card">
            <label>Last heartbeat</label>
            <strong style={{ fontSize: "0.95rem" }}>{status?.updated_at ?? "—"}</strong>
          </div>
        </div>

        <div className="actions">
          <button
            className="primary"
            disabled={busy || !online}
            onClick={() => setMode("claiming")}
          >
            Claiming mode
          </button>
          <button
            className="secondary"
            disabled={busy || !online}
            onClick={() => setMode("processing")}
          >
            Processing mode
          </button>
          <button className="secondary" disabled={busy} onClick={refreshPortal}>
            Refresh portal
          </button>
        </div>

        <div className="card" style={{ marginBottom: "0.75rem" }}>
          <label>Portal page</label>
          <div style={{ fontSize: "0.82rem", wordBreak: "break-all", color: "var(--muted)" }}>
            {status?.page_url || "—"}
          </div>
        </div>

        <label style={{ color: "var(--muted)", fontSize: "0.75rem", textTransform: "uppercase" }}>
          Recent logs
        </label>
        <div className="logs">{(status?.recent_logs || []).join("\n") || "No logs yet."}</div>
      </MotionCard>
    </main>
  );
}

function MotionCard({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="card"
      style={{
        padding: "1.25rem",
        boxShadow: "0 20px 50px rgba(0,0,0,0.25)",
      }}
    >
      {children}
    </div>
  );
}
