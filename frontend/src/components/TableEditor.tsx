import { confidenceTone, Row } from "../lib/api";

interface Props {
  columns: string[];
  rows: Row[];
  focus: { r: number; c: number } | null;
  onFocus: (r: number, c: number) => void;
  onCell: (r: number, c: number, text: string) => void;
  onColumn: (c: number, name: string) => void;
  onAddRow: (after: number) => void;
  onDeleteRow: (r: number) => void;
}

const TONE = {
  good: "",
  mid: "bg-amber-50",
  low: "bg-red-50",
};

export default function TableEditor({ columns, rows, focus, onFocus, onCell, onColumn, onAddRow, onDeleteRow }: Props) {
  return (
    <div className="overflow-auto max-h-[80vh]">
      <table className="min-w-full text-sm border-collapse">
        <thead className="sticky top-0 bg-ink-800 text-white z-10">
          <tr>
            <th className="px-2 py-2 text-left text-xs font-medium w-8">#</th>
            {columns.map((c, i) => (
              <th key={i} className="px-1 py-1 text-left font-medium">
                <input value={c} onChange={(e) => onColumn(i, e.target.value)}
                       className="w-full min-w-[7rem] bg-transparent border-b border-transparent focus:border-white outline-none px-1 py-1" />
              </th>
            ))}
            <th className="w-16"></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r} className="border-b border-ink-100 group">
              <td className="px-2 py-1 text-xs text-slate-400 tabular-nums">{r + 1}</td>
              {row.cells.map((cell, c) => {
                const active = focus?.r === r && focus?.c === c;
                const tone = cell.edited || !cell.text ? "good" : confidenceTone(cell.confidence);
                return (
                  <td key={c} className={`p-0 ${TONE[tone]} ${active ? "ring-2 ring-inset ring-ink-600" : ""}`}>
                    <input
                      value={cell.text}
                      onFocus={() => onFocus(r, c)}
                      onChange={(e) => onCell(r, c, e.target.value)}
                      title={cell.edited ? "edited" : `${Math.round(cell.confidence * 100)}% · ${cell.engine}`}
                      className={`w-full min-w-[7rem] px-2 py-1.5 bg-transparent outline-none ${cell.edited ? "italic text-ink-700" : ""}`}
                    />
                  </td>
                );
              })}
              <td className="px-1 whitespace-nowrap text-right">
                <button title="Insert row below" onClick={() => onAddRow(r)}
                        className="text-slate-300 group-hover:text-ink-600 px-1">＋</button>
                <button title="Delete row" onClick={() => onDeleteRow(r)}
                        className="text-slate-300 group-hover:text-red-600 px-1">✕</button>
              </td>
            </tr>
          ))}
          {rows.length === 0 && (
            <tr><td colSpan={columns.length + 2} className="p-6 text-center text-slate-500">
              No rows were found. <button className="underline" onClick={() => onAddRow(-1)}>Add one</button>
            </td></tr>
          )}
        </tbody>
      </table>
      <div className="px-3 py-2 text-xs text-slate-500 flex gap-4 border-t border-ink-100">
        <span><span className="inline-block w-3 h-3 bg-red-50 border border-red-200 align-middle mr-1" />low confidence</span>
        <span><span className="inline-block w-3 h-3 bg-amber-50 border border-amber-200 align-middle mr-1" />medium</span>
        <span><em>italic</em> = edited by you</span>
        <span>Click a cell to see it on the page.</span>
      </div>
    </div>
  );
}
