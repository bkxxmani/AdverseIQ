# AdversIQ Pro — Pharmaceutical Regulatory & Laboratory Verification Platform

AdversIQ Pro is a web-based pharmaceutical quality and laboratory verification platform designed to audit and reconcile pharmaceutical documents (Certificates of Analysis, HPLC Reports, TLC Reports, and Product Specifications) for missing information, calculation errors, and cross-document inconsistencies.

---

## Key Modules & Capabilities

1. **Document Ingestion & Extraction Engine**:
   - Ingestion of PDF, XLSX, CSV, and DOCX files.
   - SHA-256 cryptographic file hashing for ALCOA+ data integrity.
   - Grounded parameter extraction with page numbers, line references, and normalized coordinate bounding boxes.
2. **HPLC Analytical Workspace**:
   - Automatic extraction of chromatographic parameters (Flow rate, Column, Wavelength, Standard & Sample weights/dilutions).
   - Chromatographic Peak Table extraction ($R_t$, Area, Height, Theoretical Plates $N$, Tailing Factor $T$, Resolution $R_s$, Area %).
   - Deterministic USP/Ph. Eur. Assay % recalculation formula.
   - System suitability checks against pharmacopeial limits ($N \ge 2000$, $T \le 2.0$, $R_s \ge 1.5$).
   - Interactive SVG Chromatogram Graph plotting peak intensities against retention time.
3. **TLC Analytical Workspace**:
   - Structured report parameter parsing (Substance distance, Solvent front distance, Mobile phase, Stationary phase).
   - Deterministic $R_f$ formula calculation:
     $$R_f = \frac{\text{Distance travelled by substance}}{\text{Distance travelled by solvent front}}$$
   - Delta discrepancy detection between calculated and reported $R_f$.
   - Interactive Virtual TLC Plate Diagram showing baseline, solvent front, and migration spot.
4. **Regulatory Rule Engine (FDA & CDSCO)**:
   - US FDA 21 CFR § 211.194 (Laboratory records - complete testing data, calculations, analyst signatures).
   - US FDA 21 CFR § 211.165 (Testing and release for distribution).
   - US FDA 21 CFR Part 11 (Electronic records & audit trails).
   - CDSCO Schedule M (Good Manufacturing Practices - CoA requirements).
   - CDSCO Good Laboratory Practices (GLP - chromatographic system suitability).
   - Automated completeness checking for mandatory fields.
5. **Cross-Document Comparison & Decision-Fingerprint Engine**:
   - Reconciles repeated parameters across descriptions, tables, and peak graph values (Product Name, Batch Number, Sample ID, Assay %, Peak Area).
   - **Decision-Fingerprint Impact Analysis**: Evaluates whether a discrepancy causes a specification breach (e.g. CoA reported assay passes specification but HPLC computed assay fails $\implies$ CRITICAL finding).
6. **ALCOA+ Immutable Audit Trail & Findings Disposition**:
   - Append-only event store recording User, Timestamp, Action, Entity, Previous/New values, and mandatory justification reason.
   - Human-in-the-loop review workflow (Accept, Reject with justification, Resolve).
   - CSV export of findings for laboratory investigations.

---

## Quick Start Guide

### 1. Launch the Application
Run the following command from the project root:
```bash
python run.py
```

### 2. Access the Application
Open your web browser and navigate to:
- **Interactive Web UI**: [http://127.0.0.1:8000](http://127.0.0.1:8000)
- **Interactive REST API Documentation**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

### 3. Live Document Verification Workflow
1. Navigate to the **Ingest & Extract** tab.
2. Select your document type (Certificate of Analysis, HPLC Report, TLC Report, Product Specification, or SOP).
3. Select your document file (`.pdf`, `.xlsx`, `.csv`, `.docx`) and click **Upload & Extract Live Data**.
4. The system calculates the SHA-256 cryptographic hash, extracts tabular chromatographic peak tables, TLC distances, and repeated key-values.
5. Navigate to **Consistency Checks** to inspect repeated parameters, peak graph area concordance, and formula recalculations.
6. Explore **HPLC Peaks & Assay** to review the peak table, system suitability ($N, T, R_s$), and SVG chromatogram trace.
7. Explore **TLC Report & Rf** to inspect deterministic $R_f = d_{\text{sub}} / d_{\text{front}}$ recalculations and the virtual TLC plate.
8. Review **Discrepancy Findings** and dispose findings with ALCOA+ justification comments.

### 4. Running the Test Suite
To run the automated verification test suites:
```bash
python tests/test_all_verification.py
python tests/test_live_upload_and_calculation.py
```
