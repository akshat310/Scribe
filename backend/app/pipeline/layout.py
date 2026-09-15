"""Find the table on a page without any template.

Two strategies, tried in order:

1. Ruled grid. Register books and forms are printed with horizontal and
   vertical rules; morphological opening pulls those out and their
   projection peaks give row and column separators directly.
2. Text clustering. When there is no usable grid, the text boxes found by
   the detector are clustered into rows (by vertical overlap) and columns
   (by the gaps between x-centres across all rows).

Either way the result is a list of rows, each a list of cell boxes
[x, y, w, h] in page pixels, plus a flag saying which strategy produced it.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

Box = tuple[int, int, int, int]  # x, y, w, h


@dataclass
class Layout:
    rows: list[list[Box]]
    strategy: str  # "grid" | "text"
    n_cols: int


# ---------------------------------------------------------------------------
# Strategy 1: ruled grid
# ---------------------------------------------------------------------------
def _peaks(proj: np.ndarray, span: int, min_gap: int) -> list[int]:
    thresh = 0.35 * proj.max() if proj.max() > 0 else 1e9
    idx = np.where(proj > thresh)[0]
    if idx.size == 0:
        return []
    groups, cur = [], [idx[0]]
    for i in idx[1:]:
        if i - cur[-1] <= max(3, span // 200):
            cur.append(i)
        else:
            groups.append(int(np.mean(cur)))
            cur = [i]
    groups.append(int(np.mean(cur)))
    # Merge separators closer than min_gap: a thick rule is one line, not two.
    merged: list[int] = []
    for g in groups:
        if merged and g - merged[-1] < min_gap:
            merged[-1] = (merged[-1] + g) // 2
        else:
            merged.append(g)
    return merged


def detect_grid(gray: np.ndarray) -> tuple[list[int], list[int]]:
    """Return (row_separator_ys, column_separator_xs) of a ruled table."""
    inv = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                cv2.THRESH_BINARY_INV, 25, 12)
    h, w = gray.shape[:2]
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, w // 8), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, h // 8)))
    horiz = cv2.morphologyEx(inv, cv2.MORPH_OPEN, hk)
    vert = cv2.morphologyEx(inv, cv2.MORPH_OPEN, vk)
    rows = _peaks(horiz.sum(axis=1), h, min_gap=max(8, h // 150))
    cols = _peaks(vert.sum(axis=0), w, min_gap=max(8, w // 150))
    return rows, cols


def grid_layout(gray: np.ndarray) -> Layout | None:
    row_ys, col_xs = detect_grid(gray)
    # A table needs at least 2 rows and 2 columns of cells.
    if len(row_ys) < 3 or len(col_xs) < 3:
        return None
    h, w = gray.shape[:2]
    # Drop separators that are essentially the page edge -- they are the
    # scanner border, not the table, and would create an empty margin column.
    row_ys = [y for y in row_ys if 0.005 * h < y < 0.995 * h] or row_ys
    col_xs = [x for x in col_xs if 0.005 * w < x < 0.995 * w] or col_xs
    if len(row_ys) < 3 or len(col_xs) < 3:
        return None
    pad = 2
    rows: list[list[Box]] = []
    for y0, y1 in zip(row_ys[:-1], row_ys[1:]):
        if y1 - y0 < 10:
            continue
        cells: list[Box] = []
        for x0, x1 in zip(col_xs[:-1], col_xs[1:]):
            if x1 - x0 < 10:
                continue
            cells.append((x0 + pad, y0 + pad, max(1, x1 - x0 - 2 * pad), max(1, y1 - y0 - 2 * pad)))
        if cells:
            rows.append(cells)
    if len(rows) < 2:
        return None
    n_cols = max(len(r) for r in rows)
    # Ragged rows (a separator that only spans part of the page) are padded
    # so every row has the same number of cells.
    for r in rows:
        while len(r) < n_cols:
            last = r[-1]
            r.append((last[0] + last[2], last[1], 1, last[3]))
    return Layout(rows=rows, strategy="grid", n_cols=n_cols)


# ---------------------------------------------------------------------------
# Strategy 2: cluster detected text boxes
# ---------------------------------------------------------------------------
def _cluster_rows(boxes: list[Box]) -> list[list[Box]]:
    """Group boxes into text rows by vertical overlap of their centres."""
    if not boxes:
        return []
    boxes = sorted(boxes, key=lambda b: b[1] + b[3] / 2)
    rows: list[list[Box]] = [[boxes[0]]]
    for b in boxes[1:]:
        cur = rows[-1]
        cy = b[1] + b[3] / 2
        top = min(c[1] for c in cur)
        bot = max(c[1] + c[3] for c in cur)
        med_h = float(np.median([c[3] for c in cur]))
        if top - 0.3 * med_h <= cy <= bot + 0.3 * med_h:
            cur.append(b)
        else:
            rows.append([b])
    return [sorted(r, key=lambda b: b[0]) for r in rows]


def _column_edges(rows: list[list[Box]], page_w: int) -> list[int]:
    """Find column boundaries from gaps in the union of all x-intervals."""
    occupied = np.zeros(page_w + 1, dtype=np.int32)
    for r in rows:
        for x, _, w, _ in r:
            occupied[max(0, x):min(page_w, x + w)] += 1
    # Walk the projection and split on gaps wider than a fraction of the page.
    min_gap = max(12, page_w // 60)
    edges = [0]
    in_gap, gap_start = False, 0
    for x in range(page_w + 1):
        if occupied[x] == 0 and not in_gap:
            in_gap, gap_start = True, x
        elif occupied[x] > 0 and in_gap:
            in_gap = False
            if x - gap_start >= min_gap and gap_start > 0:
                edges.append((gap_start + x) // 2)
    edges.append(page_w)
    return edges


def text_layout(boxes: list[Box], page_w: int, page_h: int) -> Layout | None:
    rows = _cluster_rows(boxes)
    if not rows:
        return None
    edges = _column_edges(rows, page_w)
    n_cols = len(edges) - 1
    out: list[list[Box]] = []
    for r in rows:
        top = min(b[1] for b in r)
        bot = max(b[1] + b[3] for b in r)
        cells: list[Box] = []
        for x0, x1 in zip(edges[:-1], edges[1:]):
            cells.append((x0, top, x1 - x0, bot - top))
        out.append(cells)
    return Layout(rows=out, strategy="text", n_cols=n_cols)


def assign_to_cells(layout: Layout, items: list[tuple[Box, str, float]]
                    ) -> list[list[list[tuple[str, float]]]]:
    """Distribute detector hits into layout cells by box centre.

    Returns, per row, per cell, the list of (text, confidence) hits that
    landed there, left-to-right."""
    grid: list[list[list[tuple[Box, str, float]]]] = [
        [[] for _ in r] for r in layout.rows
    ]
    for box, text, conf in items:
        bx0, bx1 = box[0], box[0] + box[2]
        cy = box[1] + box[3] / 2
        for ri, r in enumerate(layout.rows):
            if not (r[0][1] <= cy < r[0][1] + r[0][3]):
                continue
            # A detector box that runs across two cells (narrow columns,
            # handwriting that spills over the rule) would carry both cells'
            # text into one. Leave such cells without a hit so each is read
            # from its own crop instead.
            covered = [ci for ci, (x, _, w, _) in enumerate(r)
                       if min(bx1, x + w) - max(bx0, x) > 0.3 * min(w, box[2])]
            if len(covered) == 1:
                grid[ri][covered[0]].append((box, text, conf))
            break
    return [[[(t, c) for _, t, c in sorted(cell, key=lambda k: k[0][0])] for cell in r]
            for r in grid]
