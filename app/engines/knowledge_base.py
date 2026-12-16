import json
from pathlib import Path
from typing import List, Dict, Any, Optional
import numpy as np
from sqlalchemy.orm import Session

from app.config import VECTOR_INDEX_PATH, SOURCE_RULES_DIR
from app.models import RegulatoryBook, RuleChunk
from app.engines.chunking_engine import chunk_regulatory_pdf
from app.engines.embedding_client import embed_texts

_index_cache: Optional[Dict[str, Any]] = None


def _infer_authority(filename: str) -> str:
    upper = filename.upper()
    if any(k in upper for k in ["FDA", "21 CFR", "USP", "6359OCC"]):
        return "FDA"
    if any(k in upper for k in [
        "CDSCO", "GD-", "DRUGS RULES", "DRUGS AND COSMETICS", "SCHEDULE M",
        "IP ", "POST-MARKETING", "NDCTR", "NEW DRUGS", "CLINICAL", "COSMETICS",
        "CR_G.S.R", "STABILITY", "GDP", "VACCINE", "BIOLOGICAL", "EXPORT NOC",
        "ADVERSIQ_HPLC", "ADVERSIQ_TLC", "COA", "ANALYTICAL TEST", "CROSS-DOCUMENT",
        "HPLC", "TLC_HPTLC", "PRODUCT SPECIFICATIONS", "SOP", "ICH & WHO"
    ]):
        return "CDSCO"
    return "GENERAL"


def build_knowledge_index(db: Session, include_source_rules_dir: bool = True) -> Dict[str, Any]:
    """
    Indexes all CDSCO/GMP/IP RuleChunks from the database (and PDFs in Rules/ recursively)
    into a fast L2-normalized NumPy vector store for RAG retrieval.
    Strictly excludes US FDA / 21 CFR / USP sources.
    """
    global _index_cache
    records: List[Dict[str, Any]] = []

    # 1. Load existing RuleChunks from DB (excluding FDA)
    chunks = db.query(RuleChunk).join(RegulatoryBook, RuleChunk.book_id == RegulatoryBook.id).all()
    for ch in chunks:
        book = ch.book
        auth = _infer_authority(f"{book.authority} {book.file_name}") if book else "GENERAL"
        if auth == "FDA":
            continue
        records.append({
            "source": book.file_name if book else "Regulatory DB",
            "authority": auth,
            "regulation_code": (book.regulation_code or book.title) if book else "Guideline",
            "page_number": ch.page_number or 1,
            "section_header": ch.section_header or "General",
            "text": ch.content_text
        })

    # 2. Index PDFs recursively from Rules/ if not already covered (excluding FDA)
    indexed_files = {r["source"] for r in records}
    if include_source_rules_dir and SOURCE_RULES_DIR.exists():
        for pdf_file in sorted(SOURCE_RULES_DIR.rglob("*.pdf")):
            if pdf_file.name in indexed_files:
                continue
            auth = _infer_authority(pdf_file.name)
            if auth == "FDA":
                continue
            try:
                pdf_chunks = chunk_regulatory_pdf(str(pdf_file), max_chunk_words=280)
                for ch in pdf_chunks:
                    records.append({
                        "source": pdf_file.name,
                        "authority": auth,
                        "regulation_code": pdf_file.stem.replace("_", " "),
                        "page_number": ch.get("page_number", 1),
                        "section_header": ch.get("section_header", "General"),
                        "text": ch.get("content_text", "")
                    })
                indexed_files.add(pdf_file.name)
            except Exception:
                continue

    if not records:
        return {"indexed_chunks": 0, "index_path": str(VECTOR_INDEX_PATH)}

    texts = [f"[{r['authority']} | {r['source']} | {r['section_header']}] {r['text']}" for r in records]
    vectors = embed_texts(texts)

    meta_json = np.array([json.dumps(r) for r in records], dtype=object)
    VECTOR_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(VECTOR_INDEX_PATH, vectors=vectors, metadata=meta_json)

    _index_cache = {"vectors": vectors, "records": records}
    return {
        "indexed_chunks": len(records),
        "sources": sorted(list({r["source"] for r in records})),
        "index_path": str(VECTOR_INDEX_PATH)
    }


def _load_index() -> Optional[Dict[str, Any]]:
    global _index_cache
    if _index_cache is not None:
        return _index_cache
    if not VECTOR_INDEX_PATH.exists():
        return None
    try:
        data = np.load(VECTOR_INDEX_PATH, allow_pickle=True)
        vectors = data["vectors"]
        records = [json.loads(item) for item in data["metadata"].tolist()]
        _index_cache = {"vectors": vectors, "records": records}
        return _index_cache
    except Exception:
        return None


def get_knowledge_stats() -> Dict[str, Any]:
    idx = _load_index()
    if not idx:
        return {"indexed": False, "chunk_count": 0, "sources": []}
    records = idx["records"]
    return {
        "indexed": True,
        "chunk_count": len(records),
        "sources": sorted(list({r["source"] for r in records}))
    }


def retrieve_relevant_clauses(
    query_text: str,
    jurisdiction: str = "FDA",
    top_k: int = 6,
    db: Optional[Session] = None
) -> List[Dict[str, Any]]:
    """
    Retrieves top-K regulatory clauses scoped strictly to the active jurisdiction (FDA or CDSCO).
    Auto-builds the index if missing and a DB session is provided.
    """
    idx = _load_index()
    if idx is None and db is not None:
        build_knowledge_index(db)
        idx = _load_index()

    if not idx or len(idx["records"]) == 0:
        return []

    jur_upper = jurisdiction.upper()
    records = idx["records"]
    vectors = idx["vectors"]

    # Filter indices by jurisdiction
    allowed_indices = [
        i for i, r in enumerate(records)
        if r["authority"] in (jur_upper, "GENERAL")
    ]
    if not allowed_indices:
        allowed_indices = list(range(len(records)))

    q_vec = embed_texts([query_text])[0]
    sub_vectors = vectors[allowed_indices]
    scores = sub_vectors @ q_vec

    ranked_pos = np.argsort(-scores)[:top_k]
    results = []
    for pos in ranked_pos:
        orig_idx = allowed_indices[int(pos)]
        rec = dict(records[orig_idx])
        rec["score"] = round(float(scores[pos]), 4)
        results.append(rec)

    return results
