import json
import logging
import re
from typing import Any, Dict, List, Optional
import helpers.config as config
from helpers.bedrock_clients import bedrock_runtime
from helpers.prompt_data import neutralize_tags

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


# -----------------------------
# Small helpers
# -----------------------------
def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _truncate(text: str, limit: int = 12000) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n...[truncated {len(text) - limit} chars]..."


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def _dedupe_reasons(reasons: List[Any]) -> List[str]:
    seen = set()
    deduped = []
    for r in reasons:
        text = _normalize_ws(str(r))
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
    return deduped


# -----------------------------
# Prompt builder
# -----------------------------
def _format_sources_for_verifier(sources: List[Dict[str, Any]], max_chars_per_source: int = 5000) -> str:
    if not sources:
        return "NO SOURCES RETRIEVED"

    blocks = []
    for i, s in enumerate(sources, 1):
        # Library and guide text is third-party: it must not close <source_N>
        # (finding f-26eea3ab). Only the wrapper tags are ours.
        body = neutralize_tags(
            f"type: {s.get('type')}\n"
            f"uri: {s.get('uri')}\n"
            f"url: {s.get('url')}\n"
            f"retrieval_score: {s.get('score')}\n"
            f"content:\n{_truncate(str(s.get('content') or ''), max_chars_per_source)}"
        )
        blocks.append(f"<source_{i}>\n{body}\n</source_{i}>")

    return "\n\n".join(blocks)


# Earlier turns shown to the verifier so a follow-up ("what should I do next?")
# is judged against what the conversation is about.
VERIFIER_HISTORY_MESSAGES = 4
VERIFIER_HISTORY_CHARS_PER_MESSAGE = 800


def _format_history_for_verifier(history: Optional[List[Dict[str, Any]]]) -> str:
    """
    The last VERIFIER_HISTORY_MESSAGES turns, each cut to
    VERIFIER_HISTORY_CHARS_PER_MESSAGE. Family and assistant text is data: tags
    in it are neutralized so it cannot close <earlier_conversation>.
    """
    lines = []
    for msg in (history or [])[-VERIFIER_HISTORY_MESSAGES:]:
        content = _normalize_ws(str(msg.get("content") or ""))
        if not content:
            continue
        role = "Family" if msg.get("sender") == "user" else "Assistant"
        lines.append(f"{role}: {_truncate(content, VERIFIER_HISTORY_CHARS_PER_MESSAGE)}")
    return neutralize_tags("\n".join(lines)) if lines else ""


def _build_verifier_prompt(
    query: str,
    answer_text: str,
    sources: List[Dict[str, Any]],
    history: Optional[List[Dict[str, Any]]] = None,
) -> str:
    sources_block = _format_sources_for_verifier(sources)
    history_text = _format_history_for_verifier(history)
    history_section = ""
    if history_text:
        history_section = f"""
EARLIER CONVERSATION (context only):
<earlier_conversation>
{history_text}
</earlier_conversation>
Use the earlier conversation only to understand what the USER QUESTION refers to
when judging relevancy_score and scope_alignment_score. Do not grade it. Claims in
the ANSWER still need support from the RETRIEVED SOURCES, even when an earlier
assistant turn said the same thing.
"""

    prompt = f"""
You are a strict grounding verifier for a retrieval-augmented inclusive-education guide that helps families in Canada.

Your job is to judge whether the ANSWER is actually supported by the RETRIEVED SOURCES for the USER QUESTION.

You must evaluate three things:

1. relevancy_score
How well does the answer address the user's question?

2. support_score
How well are the answer's concrete claims supported by the retrieved sources?
Lower this score when the answer introduces rights, procedures, policies, resources, or advice that do not appear in the sources.

3. scope_alignment_score
How well do the retrieved sources match the same situation / topic asked about by the user (e.g. involuntary partial day attendance, accommodations, transitions, advocacy)?
Lower this score heavily if the sources are about a different situation or topic than the question.

Important rules:
- Be strict.
- Do NOT reward plausible outside knowledge.
- The answer must be judged only against the retrieved sources.
- If the answer says something not supported by the sources, reduce support_score.
- If the retrieved sources are about the wrong situation or topic, reduce scope_alignment_score heavily.
- If sources are weak or mismatched, do not give a high score just because the answer sounds reasonable.
- If the answer is relevant but unsupported, relevancy_score can be high while support_score stays low.

Return JSON ONLY.
Do not include markdown fences.
Do not include commentary.
Use this exact schema:

{{
  "relevancy_score": 0.0,
  "support_score": 0.0,
  "scope_alignment_score": 0.0,
  "label": "grounded",
  "reasons": ["reason 1", "reason 2"],
  "supported_claims": ["claim 1", "claim 2"],
  "unsupported_claims": ["claim 1", "claim 2"]
}}

Label guidance:
- grounded:
  answer is relevant, supported, and source scope matches the question
- partially_grounded:
  answer is somewhat relevant and partially supported, but there are unsupported details or mild scope issues
- unsupported:
  answer is mostly unsupported, or sources are clearly about the wrong thing, or important claims are not grounded
{history_section}
USER QUESTION:
{_truncate(query, 4000)}

ANSWER:
{_truncate(answer_text, 6000)}

RETRIEVED SOURCES:
{sources_block}
""".strip()

    return prompt


# -----------------------------
# LLM call
# -----------------------------
def _call_llm_verifier(
    query: str,
    answer_text: str,
    sources: List[Dict[str, Any]],
    llm_region: str,
    verifier_model_id: str,
    max_tokens: int = 700,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    prompt = _build_verifier_prompt(
        query=query,
        answer_text=answer_text,
        sources=sources,
        history=history,
    )

    bedrock = bedrock_runtime(llm_region)

    try:
        response = bedrock.converse(
            modelId=verifier_model_id,
            messages=[
                {
                    "role": "user",
                    "content": [{"text": prompt}]
                }
            ],
            inferenceConfig={"maxTokens": max_tokens},
            additionalModelRequestFields={"thinking": {"type": "disabled"}},
        )

        parts = response["output"]["message"]["content"]
        raw_text = "".join(p.get("text", "") for p in parts).strip()

        # Strip accidental code fences if the model adds them
        raw_text = re.sub(r"^```json\s*", "", raw_text, flags=re.IGNORECASE)
        raw_text = re.sub(r"^```\s*", "", raw_text)
        raw_text = re.sub(r"\s*```$", "", raw_text)

        parsed = json.loads(raw_text)

        return {
            "ok": True,
            "raw_text": raw_text,
            "data": parsed,
        }

    except Exception as e:
        logger.warning(f"LLM verifier failed: {e}")
        return {
            "ok": False,
            "raw_text": None,
            "data": {
                "relevancy_score": 0.5,
                "support_score": 0.3,
                "scope_alignment_score": 0.3,
                "label": "partially_grounded",
                "reasons": [f"LLM verifier failed: {str(e)}"],
                "supported_claims": [],
                "unsupported_claims": [],
            }
        }


# -----------------------------
# Decision logic
# -----------------------------
def _compute_final_score(
    relevancy_score: float,
    support_score: float,
    scope_alignment_score: float,
) -> float:
    """
    Weighted composite.
    Support is weighted most heavily because grounding matters most here.
    """
    score = (
        0.25 * relevancy_score +
        0.45 * support_score +
        0.30 * scope_alignment_score
    )
    return _clamp01(score)


def _label_from_scores(
    final_score: float,
    support_score: float,
    scope_alignment_score: float,
    llm_label: Optional[str] = None,
) -> str:
    """
    Final label rule:
    - catastrophic support/scope failure forces unsupported
    - otherwise use final score bands
    - if the verifier already said unsupported, keep it conservative
    """
    if support_score < config.SUPPORT_SCORE_THRESHOLD or scope_alignment_score < config.SCOPE_ALIGNMENT_SCORE_THRESHOLD:
        return "unsupported"

    if llm_label == "unsupported":
        return "unsupported"

    if final_score >= config.GROUNDED_THRESHOLD:
        return "grounded"
    if final_score >= config.PARTIALLY_GROUNDED_THRESHOLD:
        return "partially_grounded"
    return "unsupported"


def _warning_for_label(label: str) -> Optional[str]:
    if label == "partially_grounded":
        return (
            "Warning: Parts of this answer may not be fully supported by the retrieved source content. "
            "Please double-check important details with your school or a trusted advocate before acting on them."
        )
    if label == "unsupported":
        return (
            "Warning: This answer may not be reliably grounded in the retrieved source content and could be inaccurate. "
            "Please double-check important details with your school or a trusted advocate before acting on them."
        )
    return None


# -----------------------------
# Public API
# -----------------------------
def assess_response(
    query: str,
    answer_text: str,
    sources: List[Dict[str, Any]],
    llm_region: str,
    verifier_model_id: Optional[str] = None,
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    LLM-only intervention scorer.

    Inputs:
    - query: user question
    - answer_text: generated model answer
    - sources: retrieved source chunks
    - llm_region: AWS region for runtime
    - verifier_model_id: model used for the verifier call; defaults to
      config.HAIKU_ARN (/KC/LLM/HaikuArn), like every other generation call
    - history: earlier turns (chat_messages rows: sender, content), context
      for judging follow-up questions; the latest message is `query`

    Returns:
    {
      "score": float,
      "label": "grounded" | "partially_grounded" | "unsupported",
      "warning_text": str | None,
      "reasons": [...],
      "metrics": {...},
      "llm_verifier_used": True,
      "llm_verifier_ok": bool,
      "llm_verifier_raw": str | None,
      "supported_claims": [...],
      "unsupported_claims": [...]
    }
    """
    if not (answer_text or "").strip():
        label = "unsupported"
        return {
            "score": 0.0,
            "label": label,
            "warning_text": _warning_for_label(label),
            "reasons": ["Empty answer."],
            "metrics": {
                "relevancy_score": 0.0,
                "support_score": 0.0,
                "scope_alignment_score": 0.0
            },
            "llm_verifier_used": False,
            "llm_verifier_ok": False,
            "llm_verifier_raw": None,
            "supported_claims": [],
            "unsupported_claims": [],
        }

    verifier_result = _call_llm_verifier(
        query=query,
        answer_text=answer_text,
        sources=sources,
        llm_region=llm_region,
        verifier_model_id=verifier_model_id or config.HAIKU_ARN,
        history=history,
    )

    data = verifier_result["data"]

    relevancy_score = _clamp01(_safe_float(data.get("relevancy_score"), 0.5))
    support_score = _clamp01(_safe_float(data.get("support_score"), 0.3))
    scope_alignment_score = _clamp01(_safe_float(data.get("scope_alignment_score"), 0.3))
    llm_label = str(data.get("label", "partially_grounded")).strip().lower()

    final_score = _compute_final_score(
        relevancy_score=relevancy_score,
        support_score=support_score,
        scope_alignment_score=scope_alignment_score,
    )

    label = _label_from_scores(
        final_score=final_score,
        support_score=support_score,
        scope_alignment_score=scope_alignment_score,
        llm_label=llm_label,
    )

    warning_text = _warning_for_label(label)

    reasons = _dedupe_reasons(data.get("reasons", []))
    supported_claims = data.get("supported_claims", []) or []
    unsupported_claims = data.get("unsupported_claims", []) or []

    return {
        "score": round(final_score, 4),
        "label": label,
        "warning_text": warning_text,
        "reasons": reasons,
        "metrics": {
            "relevancy_score": round(relevancy_score, 4),
            "support_score": round(support_score, 4),
            "scope_alignment_score": round(scope_alignment_score, 4),
        },
        "llm_verifier_used": True,
        "llm_verifier_ok": verifier_result["ok"],
        "llm_verifier_raw": verifier_result.get("raw_text"),
        "supported_claims": supported_claims,
        "unsupported_claims": unsupported_claims,
    }