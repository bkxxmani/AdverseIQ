from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.config import AI_MODE
from app.engines.llm_client import async_chat_json, chat_json, is_ai_available


class FindingExplanationItem(BaseModel):
    index: int = Field(description="0-based index of the finding in the input list")
    clean_title: str = Field(description="Short, clear error title without internal file/rule codes")
    why_error_occurred: str = Field(description="Clear QA explanation of what is wrong in this document and why it matters")
    step_by_step_rectification: str = Field(description="Concrete, actionable steps to correct this exact error")


class FindingExplanationBatch(BaseModel):
    executive_summary: str = Field(default="", description="2-3 sentence overall QA narrative summarizing the document findings")
    explanations: List[FindingExplanationItem] = Field(default_factory=list)


EXPLAINER_SYSTEM_PROMPT = """You are AdversIQ Pro's Senior Pharmaceutical QA & Regulatory Reviewer.
You are given deterministic verification findings (already evaluated as PASS/FAIL by code) along with document context.
Your job is to rewrite each finding into clear, plain-English QA language:
1. `clean_title`: Concise, human-readable error title (do NOT include internal rule filenames or codes like 1945_2024 09 or GD-10).
2. `why_error_occurred`: Specific explanation of what is wrong or missing in the uploaded document, referencing exact observed vs expected values.
3. `step_by_step_rectification`: Concrete steps the QC/QA team must take to fix this error.
Strict Rules:
- Do NOT invent numbers or claim a failed check passed.
- Do NOT expose internal rule filenames or repeat boilerplate text.
- Keep each field concise (1-2 clear sentences). Return valid JSON matching the schema."""


def _build_explainer_prompt(
    findings: List[Dict[str, Any]],
    domain: str,
    context_snippet: str = "",
) -> str:
    lines = []
    for idx, f in enumerate(findings[:15]):
        desc = f.get("description") or f.get("deficiency_description") or f.get("difference") or ""
        obs = f.get("value_a") or f.get("actual") or ""
        exp = f.get("value_b") or f.get("expected") or ""
        clause = f.get("rule_clause") or f.get("regulatory_reference") or f.get("binding_regulation") or f.get("evidence_reference") or ""
        lines.append(
            f"[{idx}] Sev={f.get('severity','MAJOR')} | Field={f.get('field_checked') or f.get('sub_index') or f.get('category','')} | "
            f"Observed='{str(obs)[:100]}' | Expected='{str(exp)[:100]}' | Clause='{str(clause)[:100]}' | Detail='{str(desc)[:180]}'"
        )
    ctx = f"\nDOCUMENT CONTEXT:\n{context_snippet[:900]}" if context_snippet else ""
    return f"DOMAIN: {domain}\nFINDINGS TO EXPLAIN:\n" + "\n".join(lines) + ctx


def _apply_explanations(
    findings: List[Dict[str, Any]],
    result: Optional[FindingExplanationBatch],
) -> tuple[List[Dict[str, Any]], str]:
    if not result:
        return findings, ""
    by_idx = {e.index: e for e in result.explanations}
    updated: List[Dict[str, Any]] = []
    for idx, f in enumerate(findings):
        item = dict(f)
        exp = by_idx.get(idx)
        if exp:
            if exp.clean_title:
                item["title"] = exp.clean_title
            if exp.why_error_occurred:
                item["description"] = exp.why_error_occurred
                item["reason"] = exp.why_error_occurred
                if "difference" in item and not item.get("difference"):
                    item["difference"] = exp.why_error_occurred
            if exp.step_by_step_rectification:
                item["rectification"] = exp.step_by_step_rectification
                item["decision_impact"] = exp.step_by_step_rectification
                if "recommended_action" in item:
                    item["recommended_action"] = exp.step_by_step_rectification
            item["ai_explained"] = True
        updated.append(item)
    return updated, result.executive_summary or ""


async def async_explain_findings(
    findings: List[Dict[str, Any]],
    domain: str = "CDSCO",
    context_snippet: str = "",
) -> tuple[List[Dict[str, Any]], str]:
    """Asynchronously enriches deterministic findings with grounded AI QA explanations."""
    if not findings or AI_MODE == "deterministic":
        return findings, ""
    status = is_ai_available(timeout=1.5)
    if not status.get("available"):
        return findings, ""
    prompt = _build_explainer_prompt(findings, domain, context_snippet)
    res = await async_chat_json(
        EXPLAINER_SYSTEM_PROMPT.format(domain=domain),
        prompt,
        FindingExplanationBatch,
    )
    return _apply_explanations(findings, res)


def explain_findings_sync(
    findings: List[Dict[str, Any]],
    domain: str = "BATCHING",
    context_snippet: str = "",
) -> tuple[List[Dict[str, Any]], str]:
    """Synchronously enriches deterministic findings with grounded AI QA explanations."""
    if not findings or AI_MODE == "deterministic":
        return findings, ""
    status = is_ai_available(timeout=1.5)
    if not status.get("available"):
        return findings, ""
    prompt = _build_explainer_prompt(findings, domain, context_snippet)
    res = chat_json(
        EXPLAINER_SYSTEM_PROMPT.format(domain=domain),
        prompt,
        FindingExplanationBatch,
    )
    return _apply_explanations(findings, res)
