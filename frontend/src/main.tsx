import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import "./index.css";
import { api, ApiError } from "./api/client";
import { Layout } from "./components/Layout";
import { NoData, PageTitle } from "./components/ui";
import { CommandCentre } from "./pages/CommandCentre";
import { DataHealth } from "./pages/DataHealth";
import { Login } from "./pages/Login";
import { Macro } from "./pages/Macro";
import { MarketIntelligence } from "./pages/MarketIntelligence";
import { Orders } from "./pages/Orders";
import { Approvals } from "./pages/Approvals";
import { PaperTrading } from "./pages/PaperTrading";
import { RiskCentre } from "./pages/RiskCentre";
import { Sectors } from "./pages/Sectors";
import { StrategyLab } from "./pages/StrategyLab";
import { Settings } from "./pages/Settings";
import { StockFinder } from "./pages/StockFinder";
import { StockResearch } from "./pages/StockResearch";
import { Signals } from "./pages/Signals";
import { Portfolio } from "./pages/Portfolio";
import { AuditLog } from "./pages/AuditLog";
import { EventMonitor } from "./pages/EventMonitor";
import { KnowledgeGraph } from "./pages/KnowledgeGraph";
import { Reports } from "./pages/Reports";
import { Learning } from "./pages/Learning";
import { SCREENS } from "./screens";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: (n, err) => !(err instanceof ApiError && err.status === 401) && n < 2, staleTime: 5_000 },
  },
});

function RequireAuth({ children }: { children: ReactNode }) {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const loc = useLocation();
  if (me.isLoading) return <div className="p-6 text-sm text-slate-500">Loading…</div>;
  if (me.isError) return <Navigate to="/login" state={{ from: loc }} replace />;
  return <>{children}</>;
}

function NotBuilt() {
  const loc = useLocation();
  const s = SCREENS.find((x) => x.path === loc.pathname);
  return (
    <>
      <PageTitle>{s?.label ?? "Not found"}</PageTitle>
      <NoData>{s ? `This screen is delivered in Phase ${s.phase} (docs/ROADMAP.md).` : "Unknown page."}</NoData>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            element={
              <RequireAuth>
                <Layout />
              </RequireAuth>
            }
          >
            <Route path="/" element={<CommandCentre />} />
            <Route path="/health" element={<DataHealth />} />
            <Route path="/macro" element={<Macro />} />
            <Route path="/market" element={<MarketIntelligence />} />
            <Route path="/sectors" element={<Sectors />} />
            <Route path="/strategies" element={<StrategyLab />} />
            <Route path="/risk" element={<RiskCentre />} />
            <Route path="/paper" element={<PaperTrading />} />
            <Route path="/orders" element={<Orders />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/finder" element={<StockFinder />} />
            <Route path="/research" element={<StockResearch />} />
            <Route path="/research/:symbol" element={<StockResearch />} />
            <Route path="/signals" element={<Signals />} />
            <Route path="/portfolio" element={<Portfolio />} />
            <Route path="/audit" element={<AuditLog />} />
            <Route path="/events" element={<EventMonitor />} />
            <Route path="/graph" element={<KnowledgeGraph />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/learning" element={<Learning />} />
            <Route path="*" element={<NotBuilt />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
