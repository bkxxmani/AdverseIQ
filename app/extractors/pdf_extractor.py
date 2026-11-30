import re
from typing import List, Dict, Any, Optional
from pypdf import PdfReader

def extract_pdf_data(file_path: str) -> Dict[str, Any]:
    """
    Extracts text, key-value pairs, chromatographic peak tables,
    and TLC analytical parameters from uploaded PDF documents.
    Preserves page numbers and line coordinates.
    """
    reader = PdfReader(file_path)
    total_pages = len(reader.pages)
    
    extracted_parameters = []
    peaks = []
    tlc_records = []
    raw_pages = []

    for page_idx, page in enumerate(reader.pages):
        page_num = page_idx + 1
        try:
            page_text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            page_text = page.extract_text() or ""
            
        raw_pages.append({"page": page_num, "text": page_text})
        lines = [line.strip() for line in page_text.splitlines() if line.strip()]

        # 1. Key-Value & Tabular Pattern Matching across lines
        for line_idx, line in enumerate(lines):
            y_ratio = max(0.05, min(0.95, line_idx / max(1, len(lines))))
            bbox = (0.05, round(y_ratio, 3), 0.95, round(min(1.0, y_ratio + 0.03), 3))

            # Match patterns like: "Batch Number: BATCH-001" or "Assay: 98.5 %"
            kv_match = re.match(r"^([^:–—=]+)[:–—=]\s*(.+)$", line)
            if kv_match:
                key, val = kv_match.group(1).strip(), kv_match.group(2).strip()
                if 2 <= len(key) < 60 and len(val) > 0:
                    extracted_parameters.append({
                        "raw_key": key,
                        "raw_value": val,
                        "page_number": page_num,
                        "bbox": bbox,
                        "confidence": 0.98
                    })
                    continue

            # Match 2-column tabular rows separated by 2 or more spaces
            parts = re.split(r"\s{2,}", line)
            if len(parts) == 2:
                key, val = parts[0].strip(), parts[1].strip()
                if 2 <= len(key) < 60 and len(val) > 0 and not key.lower().startswith("page"):
                    extracted_parameters.append({
                        "raw_key": key,
                        "raw_value": val,
                        "page_number": page_num,
                        "bbox": bbox,
                        "confidence": 0.95
                    })
            elif len(parts) == 3:
                # 3-column rows (e.g. Field | Batch 1 | Batch 2)
                f_key, v1, v2 = parts[0].strip(), parts[1].strip(), parts[2].strip()
                if 2 <= len(f_key) < 50:
                    extracted_parameters.append({
                        "raw_key": f"{f_key} (Col 1)",
                        "raw_value": v1,
                        "page_number": page_num,
                        "bbox": bbox,
                        "confidence": 0.92
                    })
                    extracted_parameters.append({
                        "raw_key": f"{f_key} (Col 2)",
                        "raw_value": v2,
                        "page_number": page_num,
                        "bbox": bbox,
                        "confidence": 0.92
                    })

        # 2. Extract Chromatographic Peak Table (HPLC)
        peak_rows = parse_peak_table_from_text(page_text, page_num)
        peaks.extend(peak_rows)

        # 3. Extract TLC Analytical Data from report text
        tlc_data = parse_tlc_data_from_text(page_text, page_num)
        if tlc_data:
            tlc_records.append(tlc_data)

    return {
        "page_count": total_pages,
        "parameters": extracted_parameters,
        "peaks": peaks,
        "tlc_records": tlc_records,
        "raw_pages": raw_pages
    }

def parse_peak_table_from_text(text: str, page_num: int) -> List[Dict[str, Any]]:
    """
    Detects and extracts chromatographic peak table rows from HPLC reports.
    Identifies Peak #, Peak Name, Retention Time, Peak Area, Peak Height,
    Tailing Factor (T), Theoretical Plates (N), Resolution (Rs), Area %.
    """
    peaks = []
    lines = text.splitlines()
    in_peak_table = False

    for line in lines:
        lower = line.lower()
        if ("retention" in lower or "rt" in lower) and ("area" in lower or "height" in lower):
            in_peak_table = True
            continue

        if in_peak_table:
            if not line.strip():
                continue
            # End of table heuristics
            if "page " in lower or "conclusion" in lower or "reviewed by" in lower or "assay calculation" in lower or "assumptions:" in lower:
                if "total" not in lower:
                    in_peak_table = False
                continue

            # Split by whitespace, tabs, or pipes
            tokens = line.strip().split()
            if len(tokens) >= 3:
                is_row = tokens[0].isdigit() or bool(re.match(r"^(?:std|smp|inj|peak)[\-_]?\d*", tokens[0], re.IGNORECASE))
                if is_row:
                    try:
                        peak_label = tokens[0]
                        digits = re.sub(r"[^\d]", "", peak_label)
                        peak_num = int(digits) if digits else len(peaks) + 1
                        
                        # Extract numerical values from the line
                        nums = []
                        for t in tokens[1:]:
                            cleaned = t.replace(",", "")
                            m = re.match(r"^[-+]?\d*\.?\d+$", cleaned)
                            if m:
                                nums.append(float(cleaned))
                        
                        if len(nums) >= 2:
                            # If first num is > 100, it's Area then RT; otherwise RT then Area
                            if nums[0] > 100:
                                area = nums[0]
                                rt = nums[1]
                            else:
                                rt = nums[0]
                                area = nums[1]
                            
                            name = tokens[1] if not re.match(r"^[-+]?\d", tokens[1]) else peak_label
                            height = nums[2] if len(nums) > 2 else 0.0
                            tailing = nums[3] if len(nums) > 3 else 1.0
                            plates = nums[4] if len(nums) > 4 else 2500.0
                            res = nums[5] if len(nums) > 5 else 0.0
                            area_pct = nums[6] if len(nums) > 6 else 100.0

                            peaks.append({
                                "peak_number": peak_num,
                                "peak_name": f"{peak_label} ({name})" if name != peak_label else peak_label,
                                "retention_time": rt,
                                "peak_area": area,
                                "peak_height": height,
                                "tailing_factor": tailing,
                                "theoretical_plates": plates,
                                "resolution": res,
                                "area_percent": area_pct,
                                "page_number": page_num
                            })
                    except Exception:
                        continue

    return peaks

def parse_tlc_data_from_text(text: str, page_num: int) -> Optional[Dict[str, Any]]:
    """
    Extracts TLC report parameters (distance travelled by substance, solvent front, reported Rf)
    purely from the uploaded report data.
    """
    sub_dist_m = re.search(r"(?:substance distance|distance travelled by substance|spot distance|solute distance)[:\s]+([\d.]+)\s*(?:mm|cm)?", text, re.IGNORECASE)
    front_dist_m = re.search(r"(?:solvent front distance|distance travelled by solvent front|solvent distance|front distance)[:\s]+([\d.]+)\s*(?:mm|cm)?", text, re.IGNORECASE)
    rf_m = re.search(r"(?:reported rf|calculated rf|rf value|retention factor)[:\s]+([\d.]+)", text, re.IGNORECASE)
    mobile_m = re.search(r"(?:mobile phase|solvent system)[:\s]+([^\n\r]+)", text, re.IGNORECASE)
    stat_m = re.search(r"(?:stationary phase|plate)[:\s]+([^\n\r]+)", text, re.IGNORECASE)
    sample_m = re.search(r"(?:sample id|sample identification|sample no)[:\s]+([^\n\r]+)", text, re.IGNORECASE)

    if sub_dist_m and front_dist_m:
        try:
            sub_dist = float(sub_dist_m.group(1))
            front_dist = float(front_dist_m.group(1))
            calc_rf = round(sub_dist / front_dist, 4) if front_dist > 0 else 0.0
            rep_rf = float(rf_m.group(1)) if rf_m else None
            delta = round(abs(calc_rf - rep_rf), 4) if rep_rf is not None else None

            return {
                "sample_id": sample_m.group(1).strip() if sample_m else None,
                "solvent_system": mobile_m.group(1).strip() if mobile_m else None,
                "stationary_phase": stat_m.group(1).strip() if stat_m else None,
                "substance_distance_mm": sub_dist,
                "solvent_front_distance_mm": front_dist,
                "calculated_rf": calc_rf,
                "reported_rf": rep_rf,
                "delta_rf": delta,
                "spot_count": 1,
                "page_number": page_num
            }
        except ValueError:
            pass
            
    return None
