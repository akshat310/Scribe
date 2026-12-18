import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ImageViewer from "../components/ImageViewer";
import StatusPill from "../components/StatusPill";
import TableEditor from "../components/TableEditor";
import { api, Cell, Doc, ExportFormat, Row } from "../lib/api";

export default function DocumentPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const [doc, setDoc] = useState<Doc | null>(null);
  const [error, setError] = useState<string | null>(null);   // fatal: page can't be shown
  const [notice, setNotice] = useState<string | null>(null); // recoverable: action failed
  const [columns, setColumns] = useState<string[]>([]);
  const [rows, setRows] = useState<Row[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [focus, setFocus] = useState<{ r: number; c: number } | null>(null);
  const [page, setPage] = useState(0);

  const load = useCallback(async () => {
    try {
      const d = await api.get(id);
      setDoc(d);
      // While a (re-)run is in flight the stored table is the stale one;
      // take it only once processing has finished.
      if (d.table && d.status === "done") {
        setColumns(d.table.columns);
        setRows(d.table.rows);
        setDirty(false);
        setFocus(null);
        setPage((p) => (p < d.table!.pages.length ? p : 0));
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  // Poll while the backend is still working on it.
  useEffect(() => {
    if (!doc || (doc.status !== "queued" && doc.status !== "processing")) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [doc, load]);

  const focusedCell: Cell | null = useMemo(
    () => (focus ? rows[focus.r]?.cells[focus.c] ?? null : null),
    [focus, rows],
  );

  function updateCell(r: number, c: number, text: string) {
    setRows((prev) => {
      const next = prev.map((row) => ({ ...row, cells: row.cells.map((cell) => ({ ...cell })) }));
      const cell = next[r].cells[c];
      if (cell.text !== text) {
        cell.text = text;
        cell.edited = true;
        cell.confidence = 1;
      }
      return next;
    });
    setDirty(true);
  }

  function updateColumn(c: number, name: string) {
    setColumns((prev) => prev.map((x, i) => (i === c ? name : x)));
    setDirty(true);
  }

  function addRow(after: number) {
    setRows((prev) => {
      const blank: Row = {
        page: prev[after]?.page ?? 0,
        cells: columns.map(() => ({ text: "", confidence: 1, engine: "manual", bbox: [0, 0, 0, 0], alternatives: [], edited: true })),
      };
      const next = [...prev];
      next.splice(after + 1, 0, blank);
      return next;
    });
    setDirty(true);
  }

  function deleteRow(r: number) {
    setRows((prev) => prev.filter((_, i) => i !== r));
    setFocus(null);
    setDirty(true);
  }

  async function save(): Promise<boolean> {
    setSaving(true);
    setNotice(null);
    try {
      const d = await api.saveTable(id, { columns, rows });
      setDoc(d);
      setDirty(false);
      return true;
    } catch (e) {
      setNotice(`Could not save: ${(e as Error).message}`);
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function download(format: ExportFormat) {
    // Export what the user sees: if the edits can't be saved, don't hand
    // them a file that silently lacks them.
    if (dirty && !(await save())) return;
    window.location.href = api.exportUrl(id, format);
  }

  async function reprocess() {
    if (!confirm("Re-running extraction replaces the current table, including any edits. Continue?")) return;
    setNotice(null);
    try {
      await api.reprocess(id);
      setDirty(false);
    } catch (e) {
      setNotice(`Could not re-run: ${(e as Error).message}`);
    }
    load();
  }

  async function remove() {
    if (!confirm("Delete this document?")) return;
    try {
      await api.remove(id);
      nav("/");
    } catch (e) {
      setNotice(`Could not delete: ${(e as Error).message}`);
    }
  }

  if (error) return <div className="text-red-700 bg-red-50 border border-red-200 rounded-md p-4">{error} — <Link to="/" className="underline">back</Link></div>;
  if (!doc) return <div className="text-slate-500">Loading…</div>;

  const stats = doc.table?.stats;
  const working = doc.status === "queued" || doc.status === "processing";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/" className="text-sm text-slate-500 hover:underline">← Documents</Link>
        <h1 className="text-xl font-semibold text-ink-900 truncate">{doc.filename}</h1>
        <StatusPill status={doc.status} />
        <div className="flex-1" />
        <button className="btn-ghost" onClick={reprocess} disabled={working}>Re-run extraction</button>
        <button className="btn-danger" onClick={remove}>Delete</button>
      </div>

      {working && (
        <div className="bg-amber-50 border border-amber-200 text-amber-900 rounded-md p-4 text-sm">
          <div className="font-medium">Reading the page…</div>
          <div className="mt-1 text-amber-800">
            Cleaning the image, finding the table and running two OCR models over every cell.
            Handwritten pages take longer than printed ones — usually under a minute per page.
          </div>
        </div>
      )}

      {notice && (
        <div className="bg-red-50 border border-red-200 text-red-800 rounded-md p-3 text-sm flex items-start gap-2">
          <span className="flex-1">{notice}</span>
          <button className="text-red-600 hover:underline" onClick={() => setNotice(null)}>dismiss</button>
        </div>
      )}

      {doc.status === "failed" && (
        <div className="bg-red-50 border border-red-200 text-red-800 rounded-md p-4 text-sm">
          Extraction failed: {doc.error}
        </div>
      )}

      {doc.table && stats && !working && (
        <>
          <div className="flex flex-wrap gap-3 text-sm">
            <Stat label="Rows" value={rows.length} />
            <Stat label="Columns" value={columns.length} />
            <Stat label="Avg confidence" value={stats.avg_confidence != null ? `${Math.round(stats.avg_confidence * 100)}%` : "—"} />
            <Stat label="Needs a look" value={rows.flatMap((r) => r.cells).filter((c) => c.text && c.confidence < 0.6 && !c.edited).length}
                  tone="warn" />
            <Stat label="Layout" value={doc.table.pages[0]?.strategy === "grid" ? "ruled table" : "free text"} />
            <Stat label="Took" value={`${(stats.processing_ms / 1000).toFixed(1)} s`} />
            {!doc.table.header_detected && (
              <span className="self-center text-xs text-slate-500">No header row found — column names are placeholders; click one to rename.</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 bg-white border border-ink-200 rounded-lg p-3">
            <span className="text-sm text-slate-600 mr-1">Download as</span>
            <button className="btn-primary" onClick={() => download("csv")}>CSV</button>
            <button className="btn-primary" onClick={() => download("xlsx")}>Excel</button>
            <button className="btn-primary" onClick={() => download("pdf")}>PDF</button>
            <div className="flex-1" />
            {dirty && <span className="text-xs text-amber-700">Unsaved edits</span>}
            <button className="btn-ghost" onClick={save} disabled={!dirty || saving}>{saving ? "Saving…" : "Save edits"}</button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
            <div className="lg:col-span-2 bg-white border border-ink-200 rounded-lg p-2 lg:sticky lg:top-4 self-start">
              {doc.table.pages.length > 1 && (
                <div className="flex gap-1 mb-2">
                  {doc.table.pages.map((p) => (
                    <button key={p.index} onClick={() => setPage(p.index)}
                            className={`text-xs px-2 py-1 rounded ${page === p.index ? "bg-ink-800 text-white" : "bg-ink-100 text-ink-800"}`}>
                      Page {p.index + 1}
                    </button>
                  ))}
                </div>
              )}
              <ImageViewer
                src={api.imageUrl(id, page)}
                page={doc.table.pages[page]}
                highlight={focusedCell && focus && rows[focus.r].page === page ? focusedCell.bbox : null}
              />
              {focusedCell && (
                <div className="mt-2 text-xs text-slate-600 border-t border-ink-100 pt-2">
                  <div>
                    <span className="font-medium text-ink-900">{columns[focus!.c]}</span> · row {focus!.r + 1} ·
                    read by <span className="font-mono">{focusedCell.engine || "—"}</span> at {Math.round(focusedCell.confidence * 100)}%
                  </div>
                  {focusedCell.alternatives.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1 items-center">
                      <span>Other reading:</span>
                      {focusedCell.alternatives.map((a, i) => (
                        <button key={i} onClick={() => updateCell(focus!.r, focus!.c, a.text)}
                                className="px-1.5 py-0.5 rounded bg-ink-100 hover:bg-ink-200 text-ink-900 font-mono"
                                title={`${a.engine} · ${Math.round(a.confidence * 100)}%`}>
                          {a.text || "(blank)"}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="lg:col-span-3 bg-white border border-ink-200 rounded-lg overflow-hidden">
              <TableEditor
                columns={columns} rows={rows} focus={focus}
                onFocus={(r, c) => { setFocus({ r, c }); setPage(rows[r].page); }}
                onCell={updateCell} onColumn={updateColumn} onAddRow={addRow} onDeleteRow={deleteRow}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: string | number; tone?: "warn" }) {
  const warn = tone === "warn" && Number(value) > 0;
  return (
    <div className={`px-3 py-1.5 rounded-md border ${warn ? "bg-amber-50 border-amber-200" : "bg-white border-ink-200"}`}>
      <span className="text-slate-500">{label}</span>{" "}
      <span className={`font-semibold tabular-nums ${warn ? "text-amber-800" : "text-ink-900"}`}>{value}</span>
    </div>
  );
}
