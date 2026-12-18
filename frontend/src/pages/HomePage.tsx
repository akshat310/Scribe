import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, DocSummary } from "../lib/api";
import StatusPill from "../components/StatusPill";

const ACCEPT = ".jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff,.pdf";

export default function HomePage() {
  const nav = useNavigate();
  const [docs, setDocs] = useState<DocSummary[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => api.list().then(setDocs).catch((e) => setError(e.message)), []);

  useEffect(() => { refresh(); }, [refresh]);

  // Keep polling while anything is still being processed. (Refreshing must
  // not live in an effect that depends on `docs`: every refresh produces a
  // new array, which would re-run the effect and refetch in a tight loop.)
  const pending = docs.some((d) => d.status === "queued" || d.status === "processing");
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(refresh, 2500);
    return () => clearInterval(t);
  }, [pending, refresh]);

  async function handleFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const first = await api.upload(files[0]);
      for (let i = 1; i < files.length; i++) await api.upload(files[i]);
      if (files.length === 1) nav(`/d/${first.id}`);
      else refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function remove(id: string) {
    if (!confirm("Delete this document and its extracted data?")) return;
    try {
      await api.remove(id);
    } catch (e) {
      setError((e as Error).message);
    }
    refresh();
  }

  return (
    <div className="space-y-8">
      <section>
        <h1 className="text-2xl font-semibold text-ink-900">Upload a page of handwritten records</h1>
        <p className="text-slate-600 mt-1">
          A register, ledger or form — photo, scan or PDF. Scribe finds the table, reads every cell, and lets you
          check it before downloading as CSV, Excel or PDF.
        </p>

        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); handleFiles(e.dataTransfer.files); }}
          onClick={() => inputRef.current?.click()}
          className={`mt-5 rounded-xl border-2 border-dashed p-10 text-center cursor-pointer transition
            ${drag ? "border-ink-600 bg-ink-100" : "border-ink-200 bg-white hover:border-ink-600"}`}
        >
          <input ref={inputRef} type="file" accept={ACCEPT} multiple hidden
                 onChange={(e) => handleFiles(e.target.files)} />
          <div className="text-4xl mb-2">📄</div>
          <div className="font-medium text-ink-900">{busy ? "Uploading…" : "Drop a file here, or click to choose"}</div>
          <div className="text-sm text-slate-500 mt-1">JPG, PNG, WEBP, TIFF or PDF · up to 25 MB</div>
        </div>
        {error && <div className="mt-3 text-sm text-red-700 bg-red-50 border border-red-200 rounded-md p-3">{error}</div>}
      </section>

      <section>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-lg font-semibold text-ink-900">Documents</h2>
          <button className="btn-ghost" onClick={refresh}>Refresh</button>
        </div>
        {docs.length === 0 ? (
          <div className="text-slate-500 text-sm bg-white border border-ink-200 rounded-lg p-6 text-center">
            Nothing yet — upload your first page above.
          </div>
        ) : (
          <div className="bg-white border border-ink-200 rounded-lg overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-ink-50 text-left text-slate-600">
                <tr>
                  <th className="px-4 py-2 font-medium">File</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium text-right">Rows</th>
                  <th className="px-4 py-2 font-medium text-right">Confidence</th>
                  <th className="px-4 py-2 font-medium">Uploaded</th>
                  <th className="px-4 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id} className="border-t border-ink-100 hover:bg-ink-50">
                    <td className="px-4 py-2">
                      <Link to={`/d/${d.id}`} className="text-ink-800 font-medium hover:underline">{d.filename}</Link>
                      {d.error && <div className="text-xs text-red-600 mt-0.5">{d.error}</div>}
                    </td>
                    <td className="px-4 py-2"><StatusPill status={d.status} /></td>
                    <td className="px-4 py-2 text-right tabular-nums">{d.rows ?? "—"}</td>
                    <td className="px-4 py-2 text-right tabular-nums">
                      {d.avg_confidence != null ? `${Math.round(d.avg_confidence * 100)}%` : "—"}
                    </td>
                    <td className="px-4 py-2 text-slate-500">{new Date(d.created_at).toLocaleString()}</td>
                    <td className="px-4 py-2 text-right">
                      <button className="text-xs text-red-600 hover:underline" onClick={() => remove(d.id)}>Delete</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
