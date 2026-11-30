import csv
import io
from typing import List, Dict, Any
from openpyxl import load_workbook

def extract_excel_data(file_path: str) -> Dict[str, Any]:
    wb = load_workbook(filename=file_path, data_only=True)
    parameters = []
    peaks = []
    
    for sheet_idx, sheet in enumerate(wb.worksheets):
        for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
            if not row or all(v is None for v in row):
                continue
            
            # Simple Key-Value extraction if 2 columns
            str_cells = [str(c).strip() for c in row if c is not None]
            if len(str_cells) >= 2 and len(str_cells[0]) < 50:
                y_coord = round(min(0.95, (row_idx + 1) / max(20, sheet.max_row)), 3)
                parameters.append({
                    "raw_key": str_cells[0],
                    "raw_value": str_cells[1],
                    "page_number": sheet_idx + 1,
                    "bbox": (0.05, y_coord, 0.95, y_coord + 0.04),
                    "confidence": 1.0
                })

            # Peak table detection in Excel
            if len(row) >= 4 and isinstance(row[0], (int, float)) and isinstance(row[2], (int, float)):
                try:
                    peaks.append({
                        "peak_number": int(row[0]),
                        "peak_name": str(row[1]) if len(row) > 1 else f"Peak {row[0]}",
                        "retention_time": float(row[2]),
                        "peak_area": float(row[3]),
                        "peak_height": float(row[4]) if len(row) > 4 and isinstance(row[4], (int, float)) else 0.0,
                        "tailing_factor": float(row[5]) if len(row) > 5 and isinstance(row[5], (int, float)) else 1.0,
                        "theoretical_plates": float(row[6]) if len(row) > 6 and isinstance(row[6], (int, float)) else 2500.0,
                        "resolution": float(row[7]) if len(row) > 7 and isinstance(row[7], (int, float)) else 0.0,
                        "area_percent": float(row[8]) if len(row) > 8 and isinstance(row[8], (int, float)) else 100.0,
                        "page_number": sheet_idx + 1
                    })
                except Exception:
                    pass

    return {
        "page_count": len(wb.worksheets),
        "parameters": parameters,
        "peaks": peaks,
        "tlc_records": []
    }

def extract_csv_data(file_path: str) -> Dict[str, Any]:
    parameters = []
    peaks = []
    with open(file_path, mode="r", encoding="utf-8-sig", errors="ignore") as f:
        reader = csv.reader(f)
        for row_idx, row in enumerate(reader):
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) >= 2:
                parameters.append({
                    "raw_key": row[0].strip(),
                    "raw_value": row[1].strip(),
                    "page_number": 1,
                    "bbox": (0.05, 0.1, 0.95, 0.15),
                    "confidence": 1.0
                })
    return {
        "page_count": 1,
        "parameters": parameters,
        "peaks": peaks,
        "tlc_records": []
    }
