import { useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api, type Mode } from "../api/client";
import { SCREENS } from "../screens";

const MODE_STYLE: Record<Mode, string> = {
  PAPER: "bg-sky-600 text-white",
  ASSISTED: "bg-amber-500 text-slate-950",
  AUTO: "bg-rose-600 text-white",
};

/** Mode must be visible on every screen (spec §3). */
export function ModeBanner() {
  const mode = useQuery({ queryKey: ["mode"], queryFn: api.mode, refetchInterval: 30_000 });
  if (mode.isError) {
    return <div className="bg-rose-700 px-4 py-1.5 text-center text-xs font-semibold">MODE UNKNOWN — API unreachable</div>;
  }
  const m = mode.data?.mode;
  return (
    <div className={`px-4 py-1.5 text-center text-xs font-semibold tracking-wide ${m ? MODE_STYLE[m] : "bg-slate-700"}`}>
      MODE: {m ?? "…"}
      {m === "PAPER" && " · simulated orders only · no real money at risk"}
    </div>
  );
}

export function Layout() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });

  async function logout() {
    await api.logout();
    qc.clear();
    navigate("/login");
  }

  return (
    <div className="flex min-h-screen flex-col">
      <ModeBanner />
      <div className="flex flex-1">
        <nav className="w-60 shrink-0 border-r border-slate-800 bg-slate-950 px-3 py-4">
          <div className="mb-5 px-2">
            <div className="text-lg font-bold tracking-tight text-slate-100">NEXUS AI</div>
            <div className="text-xs text-slate-500">Personal research desk · NSE</div>
          </div>
          <ul className="space-y-0.5">
            {SCREENS.map((s) => (
              <li key={s.path}>
                <NavLink
                  to={s.path}
                  end={s.path === "/"}
                  className={({ isActive }) =>
                    `flex items-center justify-between rounded px-2 py-1.5 text-sm ${
                      isActive ? "bg-slate-800 text-slate-100" : s.built ? "text-slate-300 hover:bg-slate-900" : "text-slate-600 hover:bg-slate-900"
                    }`
                  }
                >
                  <span>{s.label}</span>
                  {!s.built && <span className="text-[10px] text-slate-600">P{s.phase}</span>}
                </NavLink>
              </li>
            ))}
          </ul>
          <div className="mt-6 border-t border-slate-800 px-2 pt-3 text-xs text-slate-500">
            {me.data && <div className="mb-2">Signed in as {me.data.username}</div>}
            <button onClick={logout} className="text-slate-400 hover:text-slate-200">
              Sign out
            </button>
          </div>
        </nav>
        <main className="flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
