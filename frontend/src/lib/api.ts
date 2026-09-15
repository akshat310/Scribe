export interface Cell {
  text: string;
  confidence: number;
  engine: string;
  bbox: number[];
  alternatives: { text: string; confidence: number; engine: string }[];
  edited?: boolean;
}

export interface Row {
  page: number;
  cells: Cell[];
}

export interface PageInfo {
  index: number;
  width: number;
  height: number;
  strategy: "grid" | "text" | "none";
  rows: number;
}

export interface Table {
  columns: string[];
  header_detected: boolean;
  rows: Row[];
  pages: PageInfo[];
  stats: {
    pages: number;
    rows: number;
    columns: number;
    cells_with_text: number;
    avg_confidence: number | null;
    low_confidence_cells: number;
    edited_cells?: number;
    processing_ms: number;
  };
}

export type Status = "queued" | "processing" | "done" | "failed";

export interface DocSummary {
  id: string;
  filename: string;
  status: Status;
  error: string | null;
  created_at: string;
  updated_at: string;
  size_bytes: number;
  rows: number | null;
  columns: number | null;
  avg_confidence: number | null;
  pages: number | null;
}

export interface Doc extends Omit<DocSummary, "rows" | "columns" | "avg_confidence" | "pages"> {
  ext: string;
  table: Table | null;
}

export type ExportFormat = "csv" | "xlsx" | "pdf";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* not json */
    }
    throw new Error(detail);
  }
  if (r.status === 204) return undefined as T;
  return r.json();
}

export const api = {
  health: () => request<{ status: string; engines: Record<string, unknown> }>("/api/health"),
  list: () => request<DocSummary[]>("/api/documents"),
  get: (id: string) => request<Doc>(`/api/documents/${id}`),
  upload: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<DocSummary>("/api/documents", { method: "POST", body: fd });
  },
  saveTable: (id: string, table: { columns: string[]; rows: Row[] }) =>
    request<Doc>(`/api/documents/${id}/table`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(table),
    }),
  reprocess: (id: string) => request<DocSummary>(`/api/documents/${id}/reprocess`, { method: "POST" }),
  remove: (id: string) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  imageUrl: (id: string, page = 0) => `/api/documents/${id}/image?page=${page}`,
  exportUrl: (id: string, format: ExportFormat) => `/api/documents/${id}/export?format=${format}`,
};

export function confidenceTone(c: number): "good" | "mid" | "low" {
  if (c >= 0.85) return "good";
  if (c >= 0.6) return "mid";
  return "low";
}
