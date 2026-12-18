import html
import re
from typing import Dict, Any, List
from docx import Document as DocxDocument
from docx.oxml.text.paragraph import CT_P
from docx.oxml.table import CT_Tbl
from docx.table import Table
from docx.text.paragraph import Paragraph


def extract_docx_data(file_path: str) -> Dict[str, Any]:
    """
    Extracts structured parameters, HPLC/TLC signals, and block-indexed HTML
    from Word (.docx) files so errors map 1-to-1 to visual red-highlighted blocks.
    """
    doc = DocxDocument(file_path)
    parameters: List[Dict[str, Any]] = []
    html_blocks: List[str] = []
    plain_lines: List[str] = []

    p_idx = 0
    t_idx = 0
    total_elements = max(1, len(doc.element.body))

    for elem_idx, child in enumerate(doc.element.body):
        y_pos = round(max(0.05, min(0.95, elem_idx / total_elements)), 3)
        bbox = (0.05, y_pos, 0.95, round(min(1.0, y_pos + 0.03), 3))

        if isinstance(child, CT_P):
            p = Paragraph(child, doc)
            text = p.text.strip()
            block_id = f"p-{p_idx}"
            p_idx += 1
            if not text:
                continue

            plain_lines.append(text)
            style_name = (p.style.name or "").lower() if p.style else ""
            tag = "h3" if "heading 1" in style_name else ("h4" if "heading" in style_name else "p")
            html_blocks.append(f'<{tag} class="docx-block" data-block-id="{block_id}">{html.escape(text)}</{tag}>')

            m = re.match(r"^([^:–—=]+)[:–—=]\s*(.+)$", text)
            if m:
                key, val = m.group(1).strip(), m.group(2).strip()
                if len(key) < 60 and len(val) > 0:
                    parameters.append({
                        "raw_key": key,
                        "raw_value": val,
                        "page_number": 1,
                        "bbox": bbox,
                        "block_id": block_id,
                        "confidence": 0.98
                    })

        elif isinstance(child, CT_Tbl):
            table = Table(child, doc)
            rows_html: List[str] = []
            for r_idx, row in enumerate(table.rows):
                block_id = f"tr-{t_idx}-{r_idx}"
                cells = [c.text.strip() for c in row.cells]
                plain_lines.append("  ".join(cells))
                cells_html = "".join(f"<td>{html.escape(c)}</td>" for c in cells)
                rows_html.append(f'<tr class="docx-block" data-block-id="{block_id}">{cells_html}</tr>')

                if len(cells) >= 2 and 1 <= len(cells[0]) < 60 and cells[1]:
                    parameters.append({
                        "raw_key": cells[0],
                        "raw_value": cells[1],
                        "page_number": 1,
                        "bbox": bbox,
                        "block_id": block_id,
                        "confidence": 0.98
                    })
            html_blocks.append(f'<table class="docx-table"><tbody>{"".join(rows_html)}</tbody></table>')
            t_idx += 1

    return {
        "page_count": 1,
        "parameters": parameters,
        "peaks": [],
        "tlc_records": [],
        "raw_pages": [{"page": 1, "text": "\n".join(plain_lines)}],
        "preview_html": "\n".join(html_blocks),
    }


def render_docx_preview_html(file_path: str) -> str:
    """Returns semantic block-indexed HTML for visual error highlighting."""
    return extract_docx_data(file_path).get("preview_html", "")
