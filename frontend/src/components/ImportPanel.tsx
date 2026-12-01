import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fmtIst, type ImportResult } from "../api/client";
import { Card, NoData } from "./ui";

const INPUT = "rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs";

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

function Summary({ r }: { r: ImportResult }) {
  const counts = (["facts", "rows", "inserted", "restated", "unchanged", "already_held", "opened", "closed"] as const)
    .filter((k) => r[k] !== undefined).map((k) => `${k.replace("_", " ")} ${r[k]}`).join(" · ");
  return (
    <div className="space-y-1 text-xs">
      <p className={r.duplicate ? "text-amber-300" : "text-emerald-300"}>
        {r.duplicate ? `Already imported. ${r.note ?? ""}` : `Imported ${r.file_name}`}: {counts}
      </p>
      {r.by_type && <p className="text-slate-400">By type: {Object.entries(r.by_type).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>}
      {!!r.unresolved?.length && <p className="text-amber-300">Not in the instrument master (skipped): {r.unresolved.slice(0, 20).join(", ")}</p>}
      {!!r.errors?.length && <details className="text-rose-300"><summary>{r.errors.length} rows rejected</summary><ul className="list-disc pl-4">{r.errors.map((e) => <li key={e}>{e}</li>)}</ul></details>}
      {!!r.warnings?.length && <details className="text-amber-300"><summary>{r.warnings.length} arithmetic warnings</summary><ul className="list-disc pl-4">{r.warnings.map((e) => <li key={e}>{e}</li>)}</ul></details>}
      {!!r.unmapped?.length && <details className="text-slate-400"><summary>{r.unmapped.length} XBRL elements not mapped (config/fundamentals/xbrl_map.yaml)</summary><p className="break-all">{r.unmapped.join(", ")}</p></details>}
    </div>
  );
}

export function ImportPanel() {
  const qc = useQueryClient();
  const kinds = useQuery({ queryKey: ["import-kinds"], queryFn: api.importKinds });
  const recent = useQuery({ queryKey: ["imports"], queryFn: api.imports });
  const [kind, setKind] = useState("results_xbrl");
  const [file, setFile] = useState<File | null>(null);
  const [pub, setPub] = useState("");
  const [symbol, setSymbol] = useState("");
  const [listName, setListName] = useState("ASM");
  const [status, setStatus] = useState("PROVISIONAL");
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error("choose a file");
      return api.importFile({
        kind, file_name: file.name, content_b64: toBase64(await file.arrayBuffer()),
        published_at: pub ? `${pub}:00+05:30` : undefined, symbol: symbol || undefined,
        list_name: kind === "surveillance" ? listName : undefined, status: kind === "fii_dii" ? status : undefined,
        source_note: note || undefined,
      });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["imports"] }); },
  });
  return (
    <Card title="Import official files (decision D4)">
      <p className="mb-3 text-xs text-slate-500">
        NEXUS does not download from NSE/BSE until you have checked their terms. Download the file in your browser and import it
        here. "Published at" is when the file became public (IST). Leave it empty to use now, which is always safe: data can
        only look later than it was, never earlier. Templates for the CSV formats are in docs/DATA_SOURCES.md.
      </p>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
        <select className={INPUT} value={kind} onChange={(e) => setKind(e.target.value)}>
          {Object.entries(kinds.data ?? {}).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <input className={`${INPUT} w-60`} type="file" accept=".xml,.xbrl,.csv,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <label className="text-xs text-slate-500">Published at (IST)
          <input className={`${INPUT} ml-1`} type="datetime-local" value={pub} onChange={(e) => setPub(e.target.value)} />
        </label>
        {kind === "results_xbrl" && <input className={`${INPUT} w-28`} placeholder="symbol (optional)" value={symbol} onChange={(e) => setSymbol(e.target.value)} />}
        {kind === "surveillance" && (
          <select className={INPUT} value={listName} onChange={(e) => setListName(e.target.value)}>
            {["ASM", "GSM", "ESM", "T2T", "SUSPENDED", "FO_BAN"].map((x) => <option key={x}>{x}</option>)}
          </select>
        )}
        {kind === "fii_dii" && (
          <select className={INPUT} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option>PROVISIONAL</option><option>FINAL</option>
          </select>
        )}
        <input className={`${INPUT} w-48`} placeholder="source URL (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <button disabled={!file || m.isPending} className="rounded bg-sky-600 px-3 py-1 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40">
          {m.isPending ? "Importing…" : "Import"}
        </button>
      </form>
      {kind === "surveillance" && <p className="mt-1 text-[11px] text-slate-500">The file must be the complete current list: symbols missing from it are taken off the list.</p>}
      <div className="mt-3">
        {m.isError && <p className="text-xs text-rose-300">{m.error instanceof ApiError ? m.error.message : String(m.error)}</p>}
        {m.data && <Summary r={m.data} />}
      </div>
      <h3 className="mb-1 mt-4 text-xs font-semibold uppercase text-slate-500">Recent imports</h3>
      {recent.data && recent.data.length === 0 && <NoData>No files imported yet.</NoData>}
      {recent.data && recent.data.length > 0 && (
        <table className="w-full text-left text-xs">
          <thead className="uppercase text-slate-500"><tr>{["Imported", "Kind", "File", "Published", "Result"].map((h) => <th key={h} className="py-1 pr-2 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-800">
            {recent.data.map((f) => (
              <tr key={f.id}>
                <td className="py-1 pr-2 text-slate-400">{fmtIst(f.imported_at)}</td>
                <td className="py-1 pr-2">{f.kind}</td>
                <td className="py-1 pr-2 text-slate-400">{f.file_name}</td>
                <td className="py-1 pr-2 text-slate-400">{fmtIst(f.published_at)}</td>
                <td className="py-1 pr-2 text-slate-400">
                  {["facts", "rows", "inserted", "restated"].filter((k) => (f.result as unknown as Record<string, unknown>)[k] !== undefined)
                    .map((k) => `${k} ${(f.result as unknown as Record<string, unknown>)[k]}`).join(" · ")}
                  {!!f.result.errors?.length && <span className="text-rose-300"> · {f.result.errors.length} rejected rows</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
