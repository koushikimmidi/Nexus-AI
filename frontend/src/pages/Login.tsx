import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { ModeBanner } from "../components/Layout";

export function Login() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(username, password, totp);
      await qc.invalidateQueries();
      navigate("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Login failed");
    } finally {
      setBusy(false);
      setTotp("");
    }
  }

  const input = "w-full rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm outline-none focus:border-sky-500";
  return (
    <div className="flex min-h-screen flex-col">
      <ModeBanner />
      <div className="flex flex-1 items-center justify-center">
        <form onSubmit={submit} className="w-80 space-y-4 rounded-lg border border-slate-800 bg-slate-900/60 p-6">
          <div>
            <h1 className="text-lg font-bold">NEXUS AI</h1>
            <p className="text-xs text-slate-500">Sign in with your password and authenticator code.</p>
          </div>
          <input className={input} placeholder="Username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
          <input className={input} placeholder="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          <input className={input} placeholder="6-digit code" inputMode="numeric" autoComplete="one-time-code" maxLength={8} value={totp} onChange={(e) => setTotp(e.target.value)} />
          {error && <p className="text-xs text-rose-400">{error}</p>}
          <button disabled={busy} className="w-full rounded bg-sky-600 py-2 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50">
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>
    </div>
  );
}
