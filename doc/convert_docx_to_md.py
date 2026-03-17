#!/usr/bin/env python3
"""Convert a .docx file to well-structured Markdown, preserving headings,
tables, bold/italic formatting, and lists."""

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
import re, sys, os

def run_to_md(run):
    """Convert a single Run to markdown text."""
    text = run.text
    if not text:
        return ""
    bold = run.bold
    italic = run.italic
    if bold and italic:
        text = f"***{text}***"
    elif bold:
        text = f"**{text}**"
    elif italic:
        text = f"*{text}*"
    return text


def paragraph_to_md(para, list_counters):
    """Convert a Paragraph object to a markdown string (or None to skip)."""
    style_name = (para.style.name or "").lower()

    # --- Headings ---
    for level in range(1, 10):
        if style_name == f"heading {level}":
            text = "".join(run_to_md(r) for r in para.runs) or para.text
            return f"{'#' * level} {text.strip()}"

    # --- Lists ---
    numPr = para._element.find(
        ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr"
    )
    if numPr is not None:
        ilvl_el = numPr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}ilvl"
        )
        numId_el = numPr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numId"
        )
        ilvl = int(ilvl_el.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "0")) if ilvl_el is not None else 0
        numId = numId_el.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "0") if numId_el is not None else "0"

        indent = "  " * ilvl
        text = "".join(run_to_md(r) for r in para.runs) or para.text

        # Determine bullet vs numbered
        if "list bullet" in style_name or "list" in style_name and "number" not in style_name:
            return f"{indent}- {text.strip()}"
        elif "list number" in style_name or "number" in style_name:
            key = (numId, ilvl)
            list_counters[key] = list_counters.get(key, 0) + 1
            n = list_counters[key]
            return f"{indent}{n}. {text.strip()}"
        else:
            # Default to bullet
            return f"{indent}- {text.strip()}"

    # --- Normal / body text ---
    text = "".join(run_to_md(r) for r in para.runs)
    if not text:
        text = para.text or ""
    return text.strip()


def table_to_md(table):
    """Convert a Table object to a markdown table string."""
    rows = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            # Combine all paragraphs in a cell with <br>
            cell_text = "<br>".join(
                "".join(run_to_md(r) for r in p.runs) or p.text or ""
                for p in cell.paragraphs
            ).strip()
            # Escape pipes inside cell text
            cell_text = cell_text.replace("|", "\\|")
            cells.append(cell_text)
        rows.append(cells)

    if not rows:
        return ""

    # Deduplicate merged cells – python-docx repeats the same cell object for
    # horizontally merged cells, which produces duplicate columns.  We keep
    # track via the cell's _tc (underlying XML element) identity.
    clean_rows = []
    for row_obj, raw_cells in zip(table.rows, rows):
        seen = []
        deduped = []
        for cell_obj, cell_text in zip(row_obj.cells, raw_cells):
            tc = cell_obj._tc
            if tc not in seen:
                seen.append(tc)
                deduped.append(cell_text)
        clean_rows.append(deduped)
    rows = clean_rows

    # Normalise column count to the max across all rows
    max_cols = max(len(r) for r in rows)
    for r in rows:
        while len(r) < max_cols:
            r.append("")

    lines = []
    # Header row
    lines.append("| " + " | ".join(rows[0]) + " |")
    lines.append("| " + " | ".join(["---"] * max_cols) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def convert(docx_path, md_path):
    doc = Document(docx_path)
    md_parts = []
    list_counters = {}

    # Iterate through document body elements in order to interleave
    # paragraphs and tables correctly.
    from docx.oxml.ns import qn
    body = doc.element.body
    for child in body:
        tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        if tag == "p":
            para = None
            for p in doc.paragraphs:
                if p._element is child:
                    para = p
                    break
            if para is None:
                continue
            line = paragraph_to_md(para, list_counters)
            if line is not None:
                md_parts.append(line)
        elif tag == "tbl":
            tbl_obj = None
            for t in doc.tables:
                if t._tbl is child:
                    tbl_obj = t
                    break
            if tbl_obj is not None:
                md_parts.append("")
                md_parts.append(table_to_md(tbl_obj))
                md_parts.append("")

    md_text = "\n".join(md_parts)

    # Clean up excessive blank lines
    md_text = re.sub(r"\n{3,}", "\n\n", md_text)

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_text.strip() + "\n")

    print(f"Converted: {md_path}")


if __name__ == "__main__":
    src = "/home/sedat/development/think/doc/Vehicle_CAN_Bus_Guide_V3.0.docx"
    dst = "/home/sedat/development/think/doc/Vehicle_CAN_Bus_Guide_V3.0.md"
    convert(src, dst)
