import re
from typing import Dict, Any
from docx import Document as DocxDocument

def extract_docx_data(file_path: str) -> Dict[str, Any]:
    doc = DocxDocument(file_path)
    parameters = []
    
    # 1. Paragraphs
    for p_idx, p in enumerate(doc.paragraphs):
        text = p.text.strip()
        if not text:
            continue
        m = re.match(r"^([^:–—=]+)[:–—=]\s*(.+)$", text)
        if m:
            key, val = m.group(1).strip(), m.group(2).strip()
            if len(key) < 50:
                parameters.append({
                    "raw_key": key,
                    "raw_value": val,
                    "page_number": 1,
                    "bbox": (0.05, 0.1, 0.95, 0.15),
                    "confidence": 0.98
                })

    # 2. Tables
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if len(cells) >= 2 and len(cells[0]) < 50:
                parameters.append({
                    "raw_key": cells[0],
                    "raw_value": cells[1],
                    "page_number": 1,
                    "bbox": (0.05, 0.2, 0.95, 0.25),
                    "confidence": 0.98
                })

    return {
        "page_count": 1,
        "parameters": parameters,
        "peaks": [],
        "tlc_records": []
    }
