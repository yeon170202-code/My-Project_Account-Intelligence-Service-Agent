"""
run_batch.py
------------
Drive every file in test_emails/ through the running FastAPI server and
print a one-line summary per email.

Prerequisites:
    1. Start the server in another window:
           python src/agent.py --serve
    2. Run this script from the project root:
           python tests/run_batch.py

Optional flags:
    --endpoint URL      Override the default http://localhost:8000/process_email
    --dir PATH          Override the default test_emails/ directory
    --pattern GLOB      Run only files matching a glob, e.g. "service_*.txt"
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

# Make `from src.utils import ...` work when running from the project root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.utils import parse_email_file  # noqa: E402


DEFAULT_ENDPOINT = "http://localhost:8000/process_email"
DEFAULT_DIR = "test_emails"
DEFAULT_SAVE_DIR = "sample_outputs"


def build_payload(email: dict, mode: str, fake_id: str) -> dict:
    """
    Shape the POST body for the chosen target.

    - mode="python":  keys the FastAPI EmailIn model accepts directly.
    - mode="webhook": keys mimicking the Gmail Trigger output so the same
                     Normalize Mail1 → HTTP Request pipeline accepts the item.
    """
    if mode == "webhook":
        return {
            "id":       f"test-{fake_id}",
            "threadId": f"test-thread-{fake_id}",
            "From":     email["sender"],
            "Subject":  email["subject"],
            "snippet":  email["body"],
        }
    return email


def run_one(endpoint: str, path: Path, mode: str) -> dict:
    email = parse_email_file(path)
    payload = build_payload(email, mode, fake_id=path.stem)
    response = requests.post(endpoint, json=payload, timeout=180)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}


def save_result(save_dir: Path, stem: str, result: dict) -> Path:
    save_dir.mkdir(parents=True, exist_ok=True)
    out_path = save_dir / f"{stem}.json"
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=True), encoding="utf-8")
    return out_path


def summarize(name: str, result: dict, mode: str) -> str:
    if mode == "webhook":
        return f"{name:30s} → POST ok  response_keys={list(result.keys())}"
    notes = result.get("agent_notes") or {}
    conf = notes.get("classification_confidence")
    score = notes.get("top_retrieval_score")
    return (
        f"{name:30s} → {result.get('action', '?'):8s} "
        f"class={result.get('classification', '?'):8s} "
        f"conf={conf if conf is not None else '—':>4} "
        f"score={score if score is not None else '—':>4}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch-drive the agent over test_emails/.")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--dir", default=DEFAULT_DIR)
    parser.add_argument("--pattern", default="*.txt")
    parser.add_argument(
        "--save-dir",
        default=DEFAULT_SAVE_DIR,
        help="Directory where full JSON responses will be written.",
    )
    parser.add_argument(
        "--mode",
        choices=["python", "webhook"],
        default="python",
        help="python: post to FastAPI /process_email. webhook: post Gmail-shaped JSON to an n8n webhook URL.",
    )
    args = parser.parse_args()

    files = sorted(Path(args.dir).glob(args.pattern))
    if not files:
        print(f"No files matched {args.dir}/{args.pattern}")
        sys.exit(1)

    print(f"Driving {len(files)} email(s) through {args.endpoint}\n")

    drafts = 0
    escalations = 0
    failures = 0
    started = time.perf_counter()
    save_dir = Path(args.save_dir) if args.save_dir else None

    for path in files:
        try:
            result = run_one(args.endpoint, path, args.mode)
        except Exception as exc:
            failures += 1
            print(f"{path.name:30s} → ERROR {exc}")
            continue

        if result.get("action") == "draft":
            drafts += 1
        elif result.get("action") == "escalate":
            escalations += 1
        if save_dir is not None:
            out_path = save_result(save_dir, path.stem, result)
            print(f"{path.name:30s} -> saved {out_path}")
        print(summarize(path.name, result, args.mode))

    elapsed = time.perf_counter() - started
    print(
        f"\nDone in {elapsed:.1f}s  |  "
        f"drafts={drafts}  escalations={escalations}  failures={failures}"
    )


if __name__ == "__main__":
    main()
