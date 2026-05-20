"""
agent.py
--------
AutoVolt Support Intelligence Agent — LangGraph orchestration over Anthropic
Claude for email classification, RAG retrieval, and draft generation.

Two run modes:

1. CLI (Phase 2 testing — single email from disk):
       python src/agent.py test_emails/service_01.txt

2. HTTP server (Phase 3 — n8n posts emails to this endpoint):
       python src/agent.py --serve
       # then POST {"sender": ..., "subject": ..., "body": ...} to /process_email

The graph mirrors the workflow in agents.md:

    intake → classify → retrieve → draft → finalize → END
       \\        \\         \\
        \\        \\         \\---→ finalize (escalation)
         \\        \\------------→ finalize (escalation)
          \\---------------------→ finalize (escalation)
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import traceback
from pathlib import Path
from typing import Literal, TypedDict
from pydantic import BaseModel, ConfigDict, Field, AliasChoices

import anthropic
from dotenv import load_dotenv
from langgraph.graph import END, START, StateGraph

from utils import (
    CLASSIFICATION_THRESHOLD,
    RETRIEVAL_THRESHOLD,
    check_classification_confidence,
    check_retrieval_confidence,
    build_retrieval_query,
    format_escalation,
    get_api_key,
    extract_fault_codes,
    load_account_profiles,
    load_vectorstore,
    load_exact_service_bulletins,
    normalize_similarity,
    normalize_incoming_email_payload,
    parse_email_file,
    parse_llm_json,
    validate_email,
    with_retry,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────
MODEL_NAME            = "claude-opus-4-7"
CLASSIFY_MAX_TOKENS   = 512
DRAFT_MAX_TOKENS      = 2048
RETRIEVAL_TOP_K       = 5

SERVICE_SOURCES = {
    "service_bulletins.txt",
    "warranty_policy.txt",
    "account_profiles.txt",
}
SALES_SOURCES = {
    "ev_battery_catalog.txt",
    "pricing_tiers.txt",
    "sales_playbook.txt",
    "account_profiles.txt",
}


# ── Prompts (module-level so cache prefixes are byte-stable) ──────────────────
CLASSIFY_SYSTEM = (
    "You are a classification assistant for AutoVolt EV battery customer support. "
    "Your only job is to classify incoming customer emails as either \"service\" or "
    "\"sales\".\n\n"
    "Service requests relate to: faults, repairs, warranty claims, technical issues, "
    "degradation, fault codes.\n"
    "Sales inquiries relate to: upgrades, pricing, extended warranty purchase, new "
    "products, trade-in, fleet pricing.\n\n"
    "Respond ONLY with a JSON object of the shape:\n"
    "{\n"
    '  "classification": "service" | "sales",\n'
    '  "confidence": number between 0.0 and 1.0,\n'
    '  "reasoning": "one sentence explanation"\n'
    "}\n"
    "Do not include any other text."
)

DRAFT_SYSTEM = (
    "You are a professional customer support email writer for AutoVolt, an EV battery "
    "manufacturer. Draft a clear, accurate, and empathetic email response to a customer "
    "inquiry.\n\n"
    "Rules you MUST follow:\n"
    "1. Use ONLY the information provided in the retrieved context. Never invent, infer, "
    "or extrapolate.\n"
    "2. If the retrieved context does not contain enough information to answer part of "
    "the customer's question, insert a marker `[REVIEW: describe what is missing]` so "
    "the rep can complete it.\n"
    "3. Address the customer by name if available in the account profile.\n"
    "4. End with clear next steps for the customer.\n"
    "5. End with the generic signature line `AutoVolt Customer Support`.\n"
    "6. Keep the tone professional, warm, and concise.\n"
    "7. For service requests: acknowledge the inconvenience first, then explain the "
    "resolution and next steps.\n"
    "8. For sales inquiries: present options clearly. Include pricing only if confirmed "
    "in the retrieved context. Do not pressure.\n\n"
    "Return ONLY a JSON object of the shape:\n"
    "{\n"
    '  "subject": "Re: <original subject>",\n'
    '  "body":    "<full drafted email body>",\n'
    '  "flags":   ["<any [REVIEW] markers or notes for the rep>"]\n'
    "}\n"
    "Do not include any other text."
)


# ── Graph state ───────────────────────────────────────────────────────────────
class AgentState(TypedDict, total=False):
    email:                dict
    account:              dict | None
    classification:       str
    classification_conf:  float
    classification_why:   str
    retrieval_query:      str
    chunks:               list[dict]
    top_score:            float
    draft:                dict
    escalation:           str | None
    result:               dict


def _preview_chunk(text: str, limit: int = 180) -> str:
    """Return a compact single-line preview of retrieved chunk text."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _ensure_signature_block(body: str) -> str:
    """
    Ensure drafts end with the generic team signature.
    """
    text = body or ""
    # Remove any placeholder variant anywhere in the draft, then normalize the tail.
    text = re.sub(r"\[SIGNATURE PLACEHOLDER[^\]]*\]", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bAutoVolt Customer Support\b", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not cleaned:
        return "AutoVolt Customer Support"
    return f"{cleaned}\n\nAutoVolt Customer Support"


# ── Anthropic client (lazy) ───────────────────────────────────────────────────
_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        get_api_key()
        _client = anthropic.Anthropic()
    return _client


@with_retry
def _call_claude(
    *,
    system_text: str,
    user_text: str,
    max_tokens: int,
    json_schema: dict,
) -> dict | None:
    """
    Call Claude with a cached system prompt and a JSON-schema structured output.

    `system_text` is sent as a single cacheable block — it never varies per request
    so the same prefix is reused across every email of the same type, giving cache
    hits after the first call (subject to the 4096-token Opus 4.7 minimum).
    """
    resp = client().messages.create(
        model=MODEL_NAME,
        max_tokens=max_tokens,
        system=[{
            "type": "text",
            "text": system_text,
            "cache_control": {"type": "ephemeral"},
        }],
        messages=[{"role": "user", "content": user_text}],
        output_config={
            "format": {"type": "json_schema", "schema": json_schema},
        },
    )
    text = next((b.text for b in resp.content if b.type == "text"), "")
    return parse_llm_json(text)


# ── Schemas ───────────────────────────────────────────────────────────────────
CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "classification": {"type": "string", "enum": ["service", "sales"]},
        "confidence":     {"type": "number"},
        "reasoning":      {"type": "string"},
    },
    "required": ["classification", "confidence", "reasoning"],
    "additionalProperties": False,
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string"},
        "body":    {"type": "string"},
        "flags":   {"type": "array", "items": {"type": "string"}},
    },
    "required": ["subject", "body", "flags"],
    "additionalProperties": False,
}


# ── Nodes ─────────────────────────────────────────────────────────────────────
def node_intake(state: AgentState) -> AgentState:
    """Validate the incoming email and attach the matched account profile."""
    email = state["email"]
    accounts = load_account_profiles()
    result = validate_email(email, accounts)

    new_state: AgentState = {"account": result["account"]}
    if not result["valid"]:
        new_state["escalation"] = format_escalation(
            reason=result["reason"],
            email=email,
            classification="Unclear",
            confidence=0.0,
            retrieval_summary="Not attempted — email failed validation.",
        )
    return new_state


def node_classify(state: AgentState) -> AgentState:
    """Ask Claude whether this is a service or sales request."""
    email = state["email"]
    account = state.get("account")
    fault_codes = extract_fault_codes(
        f"{email.get('subject', '')}\n{email.get('body', '')}"
    )
    exact_bulletins = load_exact_service_bulletins(fault_codes)

    if account and exact_bulletins:
        return {
            "classification": "service",
            "classification_conf": 0.99,
            "classification_why": (
                f"Detected known service fault code(s) {', '.join(fault_codes)} "
                f"for {account['id']} and matched bulletin(s) directly."
            ),
        }

    user_text = (
        f"Sender: {email['sender']}\n"
        f"Subject: {email['subject']}\n"
        f"Body:\n{email['body']}"
    )

    try:
        parsed = _call_claude(
            system_text=CLASSIFY_SYSTEM,
            user_text=user_text,
            max_tokens=CLASSIFY_MAX_TOKENS,
            json_schema=CLASSIFY_SCHEMA,
        )
    except Exception as exc:
        return {"escalation": format_escalation(
            reason=f"Anthropic API failed after retries: {exc}",
            email=email,
        )}

    if parsed is None:
        return {"escalation": format_escalation(
            reason="Classification response was not valid JSON.",
            email=email,
        )}

    classification = parsed.get("classification", "")
    confidence     = float(parsed.get("confidence", 0.0))
    reasoning      = parsed.get("reasoning", "")

    out: AgentState = {
        "classification":      classification,
        "classification_conf": confidence,
        "classification_why":  reasoning,
    }

    if classification not in {"service", "sales"} or not check_classification_confidence(confidence):
        out["escalation"] = format_escalation(
            reason=(
                f"Classification confidence {confidence:.2f} below threshold "
                f"{CLASSIFICATION_THRESHOLD}."
            ),
            email=email,
            classification=classification or "Unclear",
            confidence=confidence,
            retrieval_summary="Not attempted — classification unconfident.",
            suggested_actions=[
                "Manually classify and route the email.",
                f"Classifier note: {reasoning}",
            ],
        )
    return out


def node_retrieve(state: AgentState) -> AgentState:
    """Vector-search the knowledge base, scoped by classification."""
    classification = state["classification"]
    account = state.get("account")
    sources = SERVICE_SOURCES if classification == "service" else SALES_SOURCES
    fault_codes = extract_fault_codes(
        f"{state['email'].get('subject', '')}\n{state['email'].get('body', '')}"
    ) if classification == "service" else []

    try:
        store = load_vectorstore()
        query = build_retrieval_query(state["email"], account, classification)
        results = store.similarity_search_with_score(
            query,
            k=RETRIEVAL_TOP_K,
            filter={"source": {"$in": list(sources)}},
        )
    except Exception as exc:
        return {"escalation": format_escalation(
            reason=f"Knowledge base retrieval failed: {exc}",
            email=state["email"],
            classification=classification.capitalize(),
            confidence=state.get("classification_conf", 0.0),
            retrieval_summary="ChromaDB error — see logs.",
        )}

    forced_chunks = load_exact_service_bulletins(fault_codes) if fault_codes else []
    chunks = [
        {
            "text":             doc.page_content,
            "source":           doc.metadata.get("source", "unknown"),
            "similarity_score": normalize_similarity(score),
        }
        for doc, score in results
    ]
    if forced_chunks:
        forced_signatures = {
            (chunk["source"], chunk["text"])
            for chunk in forced_chunks
        }
        existing_signatures = {
            (chunk["source"], chunk["text"])
            for chunk in chunks
        }
        for chunk in forced_chunks:
            signature = (chunk["source"], chunk["text"])
            if signature not in existing_signatures and signature in forced_signatures:
                chunks.insert(0, chunk)

    top_score = max((c["similarity_score"] for c in chunks), default=0.0)

    out: AgentState = {
        "chunks": chunks,
        "top_score": top_score,
        "retrieval_query": query,
    }

    if not check_retrieval_confidence(top_score):
        sources_found = ", ".join(sorted({c["source"] for c in chunks})) or "none"
        out["escalation"] = format_escalation(
            reason=(
                f"Top retrieval similarity {top_score:.2f} below threshold "
                f"{RETRIEVAL_THRESHOLD}."
            ),
            email=state["email"],
            classification=classification.capitalize(),
            confidence=state.get("classification_conf", 0.0),
            retrieval_summary=f"Searched {sources_found}; nothing closely matched.",
            suggested_actions=[
                "Review the knowledge base for missing content related to this query.",
                "Respond manually using domain knowledge.",
            ],
        )
    return out


def node_draft(state: AgentState) -> AgentState:
    """Generate the customer-facing email draft from retrieved chunks."""
    email          = state["email"]
    account        = state["account"]
    classification = state["classification"]
    chunks         = state["chunks"]

    context_block = "\n\n".join(
        f"[Source: {c['source']} · score {c['similarity_score']:.2f}]\n{c['text']}"
        for c in chunks
    )
    account_block = account["raw"] if account else "No account profile found."

    user_text = (
        f"Classification: {classification}\n\n"
        f"Retrieved context:\n{context_block}\n\n"
        f"Account profile:\n{account_block}\n\n"
        "Customer email:\n"
        f"From: {email['sender']}\n"
        f"Subject: {email['subject']}\n"
        f"Body:\n{email['body']}\n\n"
        "Draft a professional email response following all rules above."
    )

    try:
        parsed = _call_claude(
            system_text=DRAFT_SYSTEM,
            user_text=user_text,
            max_tokens=DRAFT_MAX_TOKENS,
            json_schema=DRAFT_SCHEMA,
        )
    except Exception as exc:
        return {"escalation": format_escalation(
            reason=f"Drafting API call failed after retries: {exc}",
            email=email,
            classification=classification.capitalize(),
            confidence=state.get("classification_conf", 0.0),
            retrieval_summary=f"Retrieved {len(chunks)} chunks; top score "
                              f"{state['top_score']:.2f}.",
        )}

    if parsed is None:
        return {"escalation": format_escalation(
            reason="Drafting response was not valid JSON.",
            email=email,
            classification=classification.capitalize(),
            confidence=state.get("classification_conf", 0.0),
            retrieval_summary=f"Retrieved {len(chunks)} chunks; top score "
                              f"{state['top_score']:.2f}.",
        )}

    parsed["body"] = _ensure_signature_block(parsed.get("body", ""))
    return {"draft": parsed}


def node_finalize(state: AgentState) -> AgentState:
    """
    Assemble a structured result dict that n8n can route on.

    Returns:
        {
          "action":        "draft" | "escalate",
          "classification": "service" | "sales" | "Unclear",
          "subject":        <str>  | None,
          "body":           <str>  | None,
          "agent_notes":    {...}  | None,
          "escalation":     <str>  | None,
        }
    """
    account = state.get("account")
    chunks = state.get("chunks", [])
    sources = sorted({c["source"] for c in chunks})
    top_chunk = max(chunks, key=lambda c: c.get("similarity_score", 0.0), default=None)
    retrieval_debug = None
    if top_chunk:
        retrieval_debug = {
            "top_source": top_chunk.get("source"),
            "top_score": round(top_chunk.get("similarity_score", 0.0), 2),
            "top_preview": _preview_chunk(top_chunk.get("text", "")),
        }

    if state.get("escalation"):
        return {"result": {
            "action":         "escalate",
            "classification": (state.get("classification") or "Unclear").capitalize(),
            "subject":        state["email"].get("subject"),
            "body":           state["email"].get("body"),
            "sender_email":   state["email"].get("sender"),
            "message_id":     state["email"].get("message_id"),
            "thread_id":      state["email"].get("thread_id"),
            "agent_notes": {
                "classification_confidence": round(state.get("classification_conf", 0.0), 2),
                "top_retrieval_score":       round(state.get("top_score", 0.0), 2),
                "sources_used":              sources,
                "flags":                     [],
                "account_matched":           (
                    f"{account['id']} — {account['name']}" if account else None
                ),
                "retrieval_debug":           retrieval_debug,
                "retrieval_query":           state.get("retrieval_query"),
            },
            "escalation":     state["escalation"],
        }}

    draft = state["draft"]
    return {"result": {
        "action":         "draft",
        "classification": state["classification"].capitalize(),
        "subject":        draft["subject"],
        "body":           draft["body"],
        "sender_email":   state["email"].get("sender"),
        "message_id":     state["email"].get("message_id"),
        "thread_id":      state["email"].get("thread_id"),
        "agent_notes": {
            "classification_confidence": round(state["classification_conf"], 2),
            "top_retrieval_score":       round(state.get("top_score", 0.0), 2),
            "sources_used":              sources,
            "flags":                     draft.get("flags", []),
            "account_matched":           (
                f"{account['id']} — {account['name']}" if account else None
            ),
            "retrieval_debug":           retrieval_debug,
            "retrieval_query":           state.get("retrieval_query"),
        },
        "escalation": None,
    }}


# ── Routing edges ─────────────────────────────────────────────────────────────
def route_after_intake(state: AgentState) -> Literal["classify", "finalize"]:
    return "finalize" if state.get("escalation") else "classify"


def route_after_classify(state: AgentState) -> Literal["retrieve", "finalize"]:
    return "finalize" if state.get("escalation") else "retrieve"


def route_after_retrieve(state: AgentState) -> Literal["draft", "finalize"]:
    return "finalize" if state.get("escalation") else "draft"


def route_after_draft(state: AgentState) -> Literal["finalize"]:
    return "finalize"


# ── Graph builder ─────────────────────────────────────────────────────────────
_graph = None


def build_graph():
    g = StateGraph(AgentState)
    g.add_node("intake",   node_intake)
    g.add_node("classify", node_classify)
    g.add_node("retrieve", node_retrieve)
    g.add_node("draft",    node_draft)
    g.add_node("finalize", node_finalize)

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake",   route_after_intake)
    g.add_conditional_edges("classify", route_after_classify)
    g.add_conditional_edges("retrieve", route_after_retrieve)
    g.add_conditional_edges("draft",    route_after_draft)
    g.add_edge("finalize", END)
    return g.compile()


def get_graph():
    """Build the graph once, then reuse it across requests."""
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


# ── Public entrypoints ────────────────────────────────────────────────────────
def run_email(email: dict) -> dict:
    """Run a single email dict through the agent. Returns the structured result."""
    normalized_email = normalize_incoming_email_payload(email)
    final = get_graph().invoke({"email": normalized_email})
    return final["result"]


def run_file(email_path: str | Path) -> dict:
    """Convenience: parse a test_emails/*.txt file and run it."""
    return run_email(parse_email_file(Path(email_path)))


def format_for_terminal(result: dict) -> str:
    """Pretty-print the agent result for CLI inspection."""
    if result["action"] == "escalate":
        return result["escalation"]

    notes = result["agent_notes"]
    return (
        f"Subject: {result['subject']}\n\n"
        f"{result['body']}\n\n"
        "[AGENT NOTES FOR REP — not visible to customer]\n"
        f"Sender email: {result.get('sender_email') or 'None'}\n"
        f"Message ID: {result.get('message_id') or 'None'}\n"
        f"Thread ID: {result.get('thread_id') or 'None'}\n"
        f"Classification: {result['classification']}\n"
        f"Classification confidence: {notes['classification_confidence']:.2f}\n"
        f"Top retrieval score: {notes['top_retrieval_score']:.2f}\n"
        f"Retrieved from: {', '.join(notes['sources_used']) or 'none'}\n"
        f"Flags: {', '.join(notes['flags']) or 'None'}\n"
        f"Account matched: {notes['account_matched'] or 'No'}\n"
        f"Top retrieval debug: {notes.get('retrieval_debug') or 'None'}\n"
        f"Retrieval query: {notes.get('retrieval_query') or 'None'}\n"
    )


# ── FastAPI server (Phase 3 — n8n integration) ────────────────────────────────
class EmailIn(BaseModel):
    """Request body for POST /process_email — n8n sends this from Gmail."""
    model_config = ConfigDict(populate_by_name=True)

    sender:  str = Field(
        ...,
        description="Customer email address",
        validation_alias=AliasChoices("sender", "Sender", "from", "From", "email"),
    )
    subject: str = Field(
        ...,
        description="Email subject line",
        validation_alias=AliasChoices("subject", "Subject", "mailSubject", "title"),
    )
    body:    str = Field(
        ...,
        description="Email body text",
        validation_alias=AliasChoices("body", "Body", "snippet", "textPlain", "text"),
    )
    message_id: str | None = Field(
        default=None,
        description="Gmail message ID",
        validation_alias=AliasChoices("message_id", "messageId", "id"),
    )
    thread_id: str | None = Field(
        default=None,
        description="Gmail thread ID",
        validation_alias=AliasChoices("thread_id", "threadId"),
    )


def create_app():
    """
    Build the FastAPI app. The import is done lazily so CLI usage does not
    require fastapi to be installed.
    n8n posts to POST /process_email with {sender, subject, body}.
    """
    from fastapi import FastAPI

    app = FastAPI(title="AutoVolt Support Intelligence Agent")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "model": MODEL_NAME}

    @app.post("/process_email")
    def process_email(payload: EmailIn) -> dict:
        try:
            return run_email(payload.model_dump())
        except Exception as exc:
            logger.exception("process_email failed")
            return {
                "action": "escalate",
                "classification": "Unclear",
                "subject": payload.subject,
                "body": payload.body,
                "sender_email": payload.sender,
                "message_id": payload.message_id,
                "thread_id": payload.thread_id,
                "agent_notes": None,
                "escalation": (
                    "ESCALATION NOTICE — HUMAN REVIEW REQUIRED\n"
                    f"Reason: Internal agent error: {exc}\n"
                    "Classification attempt: Unclear\n"
                    "Confidence score: 0.00\n"
                    "Retrieval result: Not available\n"
                    "Original email:\n"
                    f"From: {payload.sender}\n"
                    f"Subject: {payload.subject}\n"
                    f"Body: {payload.body}\n"
                    "Suggested next steps for rep:\n"
                    "- Review the original email and retry manually.\n"
                ),
            }

    return app


def serve(host: str = "0.0.0.0", port: int = 8000) -> None:
    import uvicorn
    uvicorn.run(create_app(), host=host, port=port)


# ── CLI ───────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="AutoVolt Support Intelligence Agent",
    )
    parser.add_argument("email_path", nargs="?",
                        help="Path to a test email .txt file (CLI mode)")
    parser.add_argument("--serve", action="store_true",
                        help="Start the FastAPI server for n8n integration")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Server host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000,
                        help="Server port (default: 8000)")
    args = parser.parse_args()

    if args.serve:
        print(f"Starting agent server on http://{args.host}:{args.port}")
        print("POST /process_email   {sender, subject, body}")
        print("GET  /healthz")
        serve(host=args.host, port=args.port)
        return

    if not args.email_path:
        parser.print_help()
        sys.exit(2)

    email_path = Path(args.email_path)
    if not email_path.exists():
        print(f"ERROR: file not found: {email_path}")
        sys.exit(1)

    print("=" * 60)
    print(f"AutoVolt Support Intelligence Agent — {email_path.name}")
    print("=" * 60)
    print(format_for_terminal(run_file(email_path)))


if __name__ == "__main__":
    main()
