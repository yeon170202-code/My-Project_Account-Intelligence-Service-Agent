"""
utils.py
--------
Shared helpers for the AutoVolt Support Intelligence Agent.

Owns:
- Email file parsing and validation (body length, language, account match)
- Account profile lookup against knowledge_base/account_profiles.txt
- Confidence-threshold checkers (retrieval 0.75, classification 0.80)
- Retry wrapper for Anthropic API calls (3 attempts, 2s/4s/8s backoff)
- Vector store loader (re-opens the Chroma DB created by ingest.py)
- Escalation-notice formatter

These helpers are consumed by agent.py (LangGraph nodes).
"""

import json
import os
import re
import time
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from langchain_community.vectorstores import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langdetect import LangDetectException, detect

# ── Paths & constants ─────────────────────────────────────────────────────────
BASE_DIR        = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR   = BASE_DIR / "knowledge_base"
CHROMA_DIR      = BASE_DIR / "chroma_db"
ACCOUNTS_FILE   = KNOWLEDGE_DIR / "account_profiles.txt"
SERVICE_BULLETINS_FILE = KNOWLEDGE_DIR / "service_bulletins.txt"

COLLECTION_NAME            = "autovolt_kb"
EMBEDDING_MODEL_NAME       = "sentence-transformers/all-MiniLM-L6-v2"

RETRIEVAL_THRESHOLD        = 0.75
CLASSIFICATION_THRESHOLD   = 0.80
MIN_BODY_LENGTH            = 10

RETRY_ATTEMPTS             = 3
RETRY_BACKOFF_SECONDS      = (2, 4, 8)


# ── Email parsing ─────────────────────────────────────────────────────────────
_HEADER_PATTERN = re.compile(
    r"^\s*(From|Subject|Date)\s*:\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def parse_email_file(path: Path) -> dict:
    """
    Parse a test email .txt file into {sender, subject, date, body}.

    The test_emails/ files use a loose header block (From/Subject/Date)
    followed by a blank line and the body.
    """
    text = Path(path).read_text(encoding="utf-8")

    headers = {m.group(1).lower(): m.group(2).strip()
               for m in _HEADER_PATTERN.finditer(text)}

    # Body = everything after the last header line, trimmed.
    last_header_end = 0
    for m in _HEADER_PATTERN.finditer(text):
        last_header_end = max(last_header_end, m.end())
    body = text[last_header_end:].strip()

    return {
        "sender":  headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "date":    headers.get("date", ""),
        "body":    body,
    }


# ── Email validation ──────────────────────────────────────────────────────────
def is_english(text: str) -> bool:
    """Return True if langdetect classifies the text as English."""
    try:
        return detect(text) == "en"
    except LangDetectException:
        return False


def _normalize_sender_value(value: str) -> str:
    """
    Extract a usable sender token from common email header formats.

    n8n/Gmail integrations often provide either:
    - a raw address: "yeon.dullin@hotmail.com"
    - a display name with address: "Yeon-Jeong Dullin <yeon.dullin@hotmail.com>"
    - a plain display name: "Yeon-Jeong Dullin"

    We prefer the email address when present; otherwise we fall back to a
    normalized display-name string for synthetic account matching.
    """
    raw = (value or "").strip().lower()
    if not raw:
        return ""

    angle_match = re.search(r"<([^>]+)>", raw)
    if angle_match:
        return angle_match.group(1).strip()

    email_match = re.search(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", raw)
    if email_match:
        return email_match.group(0).strip()

    return raw


def _normalize_person_name(value: str) -> str:
    """Normalize a person name for loose matching against account profiles."""
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


_FAULT_CODE_PATTERN = re.compile(r"\bE\d{3}\b", re.IGNORECASE)


def extract_fault_codes(text: str) -> list[str]:
    """Return unique fault codes like E204 from free-text email content."""
    seen = []
    for code in _FAULT_CODE_PATTERN.findall(text or ""):
        normalized = code.upper()
        if normalized not in seen:
            seen.append(normalized)
    return seen


def normalize_incoming_email_payload(payload: dict) -> dict:
    """
    Normalize inbound payloads from CLI, FastAPI, and n8n/Gmail.

    The HTTP Request node may forward Gmail fields with capitalized keys
    (`From`, `Subject`) or alternate body fields (`snippet`, `textPlain`).
    This helper collapses those variants into the canonical shape used by
    the agent: {sender, subject, body}.
    """
    payload = payload or {}

    sender = (
        payload.get("sender")
        or payload.get("Sender")
        or payload.get("from")
        or payload.get("From")
        or payload.get("email")
        or payload.get("emailFrom")
        or ""
    )
    subject = (
        payload.get("subject")
        or payload.get("Subject")
        or payload.get("title")
        or payload.get("mailSubject")
        or ""
    )
    body = (
        payload.get("body")
        or payload.get("Body")
        or payload.get("snippet")
        or payload.get("Snippet")
        or payload.get("textPlain")
        or payload.get("text")
        or payload.get("plainText")
        or payload.get("content")
        or ""
    )
    message_id = (
        payload.get("message_id")
        or payload.get("messageId")
        or payload.get("id")
        or (payload.get("message") or {}).get("id")
        or ""
    )
    thread_id = (
        payload.get("thread_id")
        or payload.get("threadId")
        or (payload.get("message") or {}).get("threadId")
        or ""
    )

    return {
        "sender": str(sender).strip(),
        "subject": str(subject).strip(),
        "body": str(body).strip(),
        "message_id": str(message_id).strip(),
        "thread_id": str(thread_id).strip(),
    }


def build_retrieval_query(email: dict, account: dict | None, classification: str) -> str:
    """
    Build a retrieval query that gives the vector search more context.

    For service emails, we enrich the query with the matched account profile and
    any explicit fault codes from the message. That helps known cases such as
    E204 land on the right bulletin instead of depending only on the raw email
    wording.
    """
    parts = [
        email.get("subject", ""),
        email.get("body", ""),
    ]

    if classification == "service":
        fault_codes = extract_fault_codes(f"{email.get('subject', '')}\n{email.get('body', '')}")
        if fault_codes:
            parts.extend(f"Fault code {code}" for code in fault_codes)
        if account:
            parts.append(account.get("raw", ""))
            vehicle = account.get("raw", "")
            if "Vehicle:" in vehicle:
                parts.append(vehicle)

    return "\n".join(part for part in parts if part).strip()


def load_exact_service_bulletins(fault_codes: list[str]) -> list[dict]:
    """
    Return bulletin blocks that explicitly mention one of the provided fault codes.

    This is a deterministic fallback for service cases where the knowledge base
    already has a direct bulletin match, such as E204 or E501.
    """
    fault_codes = [code.upper() for code in (fault_codes or []) if code]
    if not fault_codes:
        return []

    text = Path(SERVICE_BULLETINS_FILE).read_text(encoding="utf-8")
    blocks = re.split(r"(?m)^BULLETIN\s+([A-Z0-9-]+):\s*(.+)$", text)

    matches: list[dict] = []
    for bulletin_id, title, block in zip(blocks[1::3], blocks[2::3], blocks[3::3]):
        full_block = f"BULLETIN {bulletin_id}: {title}\n{block.strip()}"
        normalized_block = full_block.upper()
        if any(code in normalized_block for code in fault_codes):
            matches.append({
                "text": full_block,
                "source": "service_bulletins.txt",
                "similarity_score": 1.0,
            })

    return matches


def validate_email(email: dict, accounts: dict) -> dict:
    """
    Validate an incoming parsed email against the rules in agents.md.

    Returns {"valid": bool, "reason": str|None, "account": dict|None}.
    `accounts` is the dict produced by load_account_profiles().
    """
    body = (email.get("body") or "").strip()
    sender = _normalize_sender_value(email.get("sender") or "")

    if len(body) < MIN_BODY_LENGTH:
        return {"valid": False,
                "reason": "Email body is empty or too short.",
                "account": None}

    if not is_english(body):
        return {"valid": False,
                "reason": "Email is not in English.",
                "account": None}

    account = accounts.get(sender)

    if account is None and sender:
        sender_name = _normalize_person_name(sender)
        for profile in accounts.values():
            profile_names = filter(None, (
                profile.get("name", ""),
                profile.get("contact", ""),
            ))
            if sender_name and any(
                sender_name == _normalize_person_name(name)
                for name in profile_names
            ):
                account = profile
                break

    if account is None:
        return {"valid": False,
                "reason": "Sender email does not match any account profile.",
                "account": None}

    return {"valid": True, "reason": None, "account": account}


# ── Account profile lookup ────────────────────────────────────────────────────
def load_account_profiles(path: Path = ACCOUNTS_FILE) -> dict:
    """
    Parse account_profiles.txt into {email_lowercase: {id, name, email, raw}}.

    `raw` is the full text block for the account, so it can be passed
    verbatim to the drafting prompt for personalization.
    """
    text = Path(path).read_text(encoding="utf-8")

    accounts: dict = {}
    # Split on "ACCOUNT NNN" headers. The first split element is the file
    # header ("Customer Account Profiles") which we discard.
    blocks = re.split(r"(?m)^ACCOUNT\s+(\d+)\s*$", text)
    # re.split with one capture group yields: [pre, id1, block1, id2, block2, ...]
    for account_id, block in zip(blocks[1::2], blocks[2::2]):
        name_match  = re.search(r"^Name:\s*(.+)$",  block, re.MULTILINE)
        email_match = re.search(r"^Email:\s*(.+)$", block, re.MULTILINE)
        # Some accounts (e.g. fleet) use "Contact:" for the human name.
        if name_match is None:
            name_match = re.search(r"^Contact:\s*(.+)$", block, re.MULTILINE)
        contact_match = re.search(r"^Contact:\s*(.+)$", block, re.MULTILINE)

        if email_match is None:
            continue

        email = email_match.group(1).strip().lower()
        accounts[email] = {
            "id":    f"ACCOUNT {account_id.strip()}",
            "name":  name_match.group(1).strip() if name_match else "",
            "contact": contact_match.group(1).strip() if contact_match else "",
            "email": email,
            "raw":   f"ACCOUNT {account_id.strip()}\n{block.strip()}",
        }

    return accounts


# ── Confidence checkers ───────────────────────────────────────────────────────
def check_retrieval_confidence(top_score: float) -> bool:
    """True if the top similarity score meets the 0.75 retrieval threshold."""
    return top_score is not None and top_score >= RETRIEVAL_THRESHOLD


def check_classification_confidence(confidence: float) -> bool:
    """True if classification confidence meets the 0.80 threshold."""
    return confidence is not None and confidence >= CLASSIFICATION_THRESHOLD


# ── Score normalization ───────────────────────────────────────────────────────
def normalize_similarity(distance: float) -> float:
    """
    Chroma's similarity_search_with_score returns a distance (lower is better),
    not a similarity. Convert to a 0..1 similarity so the 0.75 threshold in
    agents.md applies as documented.

    For the default L2 distance on normalized embeddings, distance is in [0, 2]
    and similarity = 1 - distance/2.
    """
    if distance is None:
        return 0.0
    return max(0.0, min(1.0, 1.0 - float(distance) / 2.0))


# ── Retry wrapper ─────────────────────────────────────────────────────────────
def with_retry(fn: Callable) -> Callable:
    """
    Retry an Anthropic API call up to 3 times with 2s/4s/8s backoff.

    Re-raises the final exception if all attempts fail so the caller
    can trigger the escalation path defined in agents.md.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs) -> Any:
        last_exc: Exception | None = None
        for attempt in range(RETRY_ATTEMPTS):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                last_exc = exc
                if attempt < RETRY_ATTEMPTS - 1:
                    time.sleep(RETRY_BACKOFF_SECONDS[attempt])
        assert last_exc is not None
        raise last_exc
    return wrapper


# ── Vector store loader ───────────────────────────────────────────────────────
def load_vectorstore(chroma_dir: Path = CHROMA_DIR) -> Chroma:
    """
    Open the Chroma DB created by ingest.py.

    Raises FileNotFoundError if ingest.py has not been run yet — the
    caller should treat this as a fatal startup error, not a per-email
    escalation.
    """
    if not Path(chroma_dir).exists():
        raise FileNotFoundError(
            f"Chroma DB not found at {chroma_dir}. "
            f"Run `python src/ingest.py` first."
        )

    embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL_NAME)
    return Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(chroma_dir),
    )


# ── LLM JSON parsing ──────────────────────────────────────────────────────────
def parse_llm_json(text: str) -> dict | None:
    """
    Extract a JSON object from an LLM response.

    Claude usually returns clean JSON when asked, but sometimes wraps it
    in ```json ... ``` fences or a short preamble. Returns None on failure
    so the caller can decide between a retry and an escalation.
    """
    if not text:
        return None

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else None

    if candidate is None:
        start = text.find("{")
        end   = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = text[start:end + 1]

    if candidate is None:
        return None

    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


# ── Output formatters ─────────────────────────────────────────────────────────
def format_escalation(
    reason: str,
    email: dict,
    classification: str = "Unclear",
    confidence: float = 0.0,
    retrieval_summary: str = "Not attempted",
    suggested_actions: list[str] | None = None,
) -> str:
    """
    Build the ESCALATION NOTICE block defined in agents.md.
    """
    actions = suggested_actions or [
        "Review the original email and respond manually.",
    ]
    actions_block = "\n".join(f"- {a}" for a in actions)

    return (
        "ESCALATION NOTICE — HUMAN REVIEW REQUIRED\n"
        f"Reason: {reason}\n"
        f"Classification attempt: {classification}\n"
        f"Confidence score: {confidence:.2f}\n"
        f"Retrieval result: {retrieval_summary}\n"
        "Original email:\n"
        f"From: {email.get('sender', '')}\n"
        f"Subject: {email.get('subject', '')}\n"
        f"Body: {email.get('body', '')}\n"
        "Suggested next steps for rep:\n"
        f"{actions_block}\n"
    )


def get_api_key() -> str:
    """Return the Anthropic API key from the environment, or raise."""
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY not set in environment / .env")
    return key
