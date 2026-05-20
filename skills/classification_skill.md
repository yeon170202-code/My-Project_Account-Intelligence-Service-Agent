# skills/classification_skill.md

## Skill: Email Classification

**Skill ID:** classification_skill
**Version:** 1.0
**Used by:** LangGraph Node 2
**Last updated:** May 2026

---

## Purpose

Classify an incoming customer email as either a
**service request** or a **sales inquiry** so that
the correct retrieval and drafting path is triggered.

Accurate classification is critical — a misclassified
email retrieves the wrong context and produces an
irrelevant or incorrect draft.

---

## How It Works

1. The validated email content (sender, subject, body)
   is passed to the Anthropic Claude API
2. A focused classification prompt instructs Claude to
   output only "service" or "sales" with a confidence
   score between 0.0 and 1.0
3. The result is returned as structured JSON
4. If confidence is below 0.80, the email is flagged
   for escalation before retrieval is attempted
5. If the API call fails, retry logic in utils.py
   fires (3 retries with exponential backoff)

---

## Input

```python
{
  "sender": str,   # customer email address
  "subject": str,  # email subject line
  "body": str      # email body text
}
```

---

## Output

```python
{
  "classification": str,    # "service" or "sales"
  "confidence": float,      # 0.0 to 1.0
  "reasoning": str          # one sentence explaining classification
}
```

---

## Classification Rules

| Category | Signal Words & Patterns |
|---|---|
| Service | fault code, not working, broken, degradation, reduced range, warning light, repair, replacement, warranty claim, cold weather performance, charging issue |
| Sales | upgrade, pricing, how much, extend warranty, better battery, competitor, range improvement, new model, trade-in, fleet |
| Escalate | ambiguous mix of service and sales signals, no clear intent, very short body, unusual or unexpected content |

---

## Confidence Threshold

- **Threshold:** 0.80 for classification confidence
- **Above threshold:** proceed to retrieval with
  classified path
- **Below threshold:** escalate immediately — do not
  attempt retrieval with an uncertain classification
- **Rationale:** A misclassified email retrieves the
  wrong documents entirely, producing a draft that
  is irrelevant or potentially harmful to the
  customer relationship

---

## Classification Prompt Structure

System:
You are a classification assistant for AutoVolt EV battery
customer support. Your only job is to classify incoming
customer emails as either "service" or "sales".
Service requests relate to: faults, repairs, warranty
claims, technical issues, degradation, fault codes.
Sales inquiries relate to: upgrades, pricing, extended
warranty purchase, new products, trade-in, fleet pricing.
Respond only in this JSON format:
{
"classification": "service" or "sales",
"confidence": 0.0 to 1.0,
"reasoning": "one sentence explanation"
}
Do not include any other text.
User:
Sender: [sender email]
Subject: [subject]
Body: [email body]

---

## Error Handling

| Error | Behavior |
|---|---|
| API returns malformed JSON | Retry once, then escalate with parsing error logged |
| API timeout or failure | Retry up to 3 times (2s/4s/8s backoff), then escalate |
| Confidence below 0.80 | Escalate with classification attempt and reasoning included |
| Response contains neither "service" nor "sales" | Treat as low confidence, escalate immediately |

---

## Example Usage

```python
from src.agent import classify_email

result = classify_email(
    sender="thomas.mueller@email.com",
    subject="Fault code E204 on my AutoVolt A5",
    body="Hi, my car is showing fault code E204 and the range
          has dropped significantly. Is this covered under warranty?"
)

# Example output:
# {
#   "classification": "service",
#   "confidence": 0.96,
#   "reasoning": "Customer reports a specific fault code and asks
#                 about warranty coverage — clear service request."
# }
```

---

## Notes

- Classification runs before retrieval — it is the
  routing decision that determines the entire
  downstream workflow
- The reasoning field is logged for every run to
  support quality review and future prompt improvement
- Edge cases (emails mixing service and sales intent)
  are intentionally escalated rather than forced into
  one category — accuracy over coverage