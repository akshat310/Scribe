"""Turn a reviewed table into a downloadable file."""
from __future__ import annotations

import csv
import html
import io
import os
from typing import Any


def _table(doc: dict[str, Any]) -> tuple[list[str], list[list[str]]]:
    cols = list(doc["table"]["columns"])
    rows = [[c["text"] for c in r["cells"]] for r in doc["table"]["rows"]]
    return cols, rows


def to_csv(doc: dict[str, Any]) -> bytes:
    cols, rows = _table(doc)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens it as UTF-8


def to_xlsx(doc: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    cols, rows = _table(doc)
    wb = Workbook()
    ws = wb.active
    ws.title = "Records"
    ws.append(cols)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(vertical="center")
    low = PatternFill("solid", fgColor="FFF3CD")
    for ri, (row, src) in enumerate(zip(rows, doc["table"]["rows"]), start=2):
        ws.append(row)
        # Flag cells the model was unsure about and nobody has corrected.
        for ci, c in enumerate(src["cells"], start=1):
            if c["text"] and c["confidence"] < 0.6 and not c.get("edited"):
                ws.cell(row=ri, column=ci).fill = low
    for i, col in enumerate(cols, start=1):
        width = max([len(col)] + [len(r[i - 1]) for r in rows if i - 1 < len(r)]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, width))
    ws.freeze_panes = "A2"

    meta = wb.create_sheet("About")
    meta.append(["Source file", doc["filename"]])
    meta.append(["Extracted at", doc["created_at"]])
    meta.append(["Rows", len(rows)])
    meta.append(["Average confidence", doc["table"].get("stats", {}).get("avg_confidence")])
    meta.append(["Note", "Highlighted cells in 'Records' were low-confidence and not reviewed."])
    meta.column_dimensions["A"].width = 22
    meta.column_dimensions["B"].width = 60

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(doc: dict[str, Any], image_paths: list[str]) -> bytes:
    """A report: one page per source image, then the extracted table.
    Built with PyMuPDF's Story (HTML -> PDF) so no extra dependency."""
    import fitz

    cols, rows = _table(doc)
    out = fitz.open()

    # Source page images first.
    for p in image_paths:
        if not os.path.isfile(p):
            continue
        img = fitz.open(p)
        rect = img[0].rect
        page = out.new_page(width=595, height=842)  # A4 portrait, points
        scale = min((595 - 40) / rect.width, (842 - 60) / rect.height)
        w, h = rect.width * scale, rect.height * scale
        page.insert_text((20, 30), f"Source: {doc['filename']}", fontsize=10, color=(0.3, 0.3, 0.3))
        page.insert_image(fitz.Rect(20, 40, 20 + w, 40 + h), filename=p)
        img.close()

    # Then the table, flowed across as many pages as it needs.
    head = "".join(f"<th>{html.escape(c)}</th>" for c in cols)
    body = []
    for r, src in zip(rows, doc["table"]["rows"]):
        tds = []
        for v, c in zip(r, src["cells"]):
            cls = ' class="low"' if v and c["confidence"] < 0.6 and not c.get("edited") else ""
            tds.append(f"<td{cls}>{html.escape(v)}</td>")
        body.append("<tr>" + "".join(tds) + "</tr>")
    stats = doc["table"].get("stats", {})
    avg = stats.get("avg_confidence")
    html_doc = f"""
    <h1>Extracted records</h1>
    <p class="meta">{html.escape(doc['filename'])} &middot; {len(rows)} rows &middot;
       average confidence {f'{avg:.0%}' if avg is not None else 'n/a'} &middot;
       extracted {html.escape(doc['created_at'][:19].replace('T', ' '))}</p>
    <table>
      <thead><tr>{head}</tr></thead>
      <tbody>{''.join(body)}</tbody>
    </table>
    <p class="meta">Shaded cells were read with low confidence and not corrected during review.</p>
    """
    css = """
    body { font-family: sans-serif; font-size: 9pt; color: #1a1a1a; }
    h1 { font-size: 16pt; margin: 0 0 4pt 0; }
    .meta { color: #666; font-size: 8pt; margin: 0 0 10pt 0; }
    table { border-collapse: collapse; width: 100%; }
    th { color: #1F3A5F; font-weight: bold; text-align: left; padding: 4pt 6pt;
         font-size: 8.5pt; border-bottom: 1pt solid #1F3A5F; }
    td { border-bottom: 0.5pt solid #ccc; padding: 3pt 6pt; }
    td.low { background: #FFF3CD; }
    """
    story = fitz.Story(html=html_doc, user_css=css)
    landscape = len(cols) > 6
    pw, ph = (842, 595) if landscape else (595, 842)
    table_buf = io.BytesIO()
    writer = fitz.DocumentWriter(table_buf)
    more = True
    while more:
        dev = writer.begin_page(fitz.Rect(0, 0, pw, ph))
        more, _ = story.place(fitz.Rect(24, 24, pw - 24, ph - 24))
        story.draw(dev)
        writer.end_page()
    writer.close()

    with fitz.open(stream=table_buf.getvalue(), filetype="pdf") as table_pdf:
        out.insert_pdf(table_pdf)
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    return data


FORMATS = {
    "csv": ("text/csv", ".csv"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
    "pdf": ("application/pdf", ".pdf"),
}
