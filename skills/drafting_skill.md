# skills/drafting_skill.md

## Skill: Email Draft Generation

**Skill ID:** drafting_skill
**Version:** 1.0
**Used by:** LangGraph Node 5a
**Last updated:** May 2026

---

## Purpose

Generate a professional, accurate, customer-facing email
draft using only the context retrieved from the AutoVolt
knowledge base.

The draft is always intended for rep review before sending.
It must be accurate, empathetic, and actionable — requiring
minimal editing by the rep.

---

## How It Works

1. Retrieved context chunks and the original customer email
   are passed to the Anthropic Claude API
2. A structured drafting prompt instructs Claude to write
   a professional email using only the retrieved content
3. Claude returns a complete email draft in the required
   format (see Output Format below)
4. The draft is wrapped in a structured JSON output with
   agent metadata for the rep
5. Any gaps in retrieved context are flagged inline
   using [REVIEW: reason] markers
6. If the API call fails, retry logic fires (3 retries
   with exponential backoff)

---

## Input

```python
{
  "customer_email": {
    "sender": str,
    "subject": str,
    "body": str
  },
  "classification": str,      # "service" or "sales"
  "retrieved_chunks": [
    {
      "text": str,
      "source": str,
      "similarity_score": float
    }
  ],
  "account_profile": str      # matched account text or "not found"
}
```

---

## Output

```python
{
  "draft_email": {
    "subject": str,           # Re: [original subject]
    "body": str               # full drafted email body
  },
  "agent_notes": {
    "classification": str,
    "confidence_score": float,
    "sources_used": [str],    # list of source documents
    "flags": [str]            # list of [REVIEW] markers if any
  }
}
```

---

## Drafting Prompt Structure

System:
You are a professional customer support email writer for
AutoVolt, an EV battery manufacturer. Your job is to draft
a clear, accurate, and empathetic email response to a
customer inquiry.
Rules you must follow:

Use ONLY the information provided in the retrieved context
below. Never invent, infer, or extrapolate.
If the retrieved context does not contain enough information
to answer part of the customer's question, insert a marker:
[REVIEW: describe what is missing] so the rep can complete it.
Always address the customer by name if available in the
account profile.
Always end with clear next steps for the customer.
Always end the draft with the generic signature line `AutoVolt Customer Support`.
Keep the tone professional, warm, and concise.
For service requests: acknowledge the inconvenience first,
then explain the resolution and next steps.
For sales inquiries: present options clearly, include
pricing only if confirmed in retrieved context, do not pressure.

Retrieved context:
[retrieved chunks inserted here]
Account profile:
[account profile text or "No account profile found"]
User:
Classification: [service or sales]
Customer email:
From: [sender]
Subject: [subject]
Body: [email body]
Draft a professional email response following all rules above.

---

## Few-Shot Examples

### Example 1 — Service Draft

Subject: Re: Fault code E204 on my AutoVolt A5
Dear Thomas,
Thank you for contacting AutoVolt support. We are sorry
to hear you are experiencing issues with your vehicle.
Based on the fault code E204 you have reported, this
indicates a cell imbalance in your PowerCore 90 battery.
This is a known issue covered under Service Bulletin
SB-002. The recommended resolution is a full battery
conditioning cycle using the AutoVolt Service Tool (AST).
Your battery is currently under standard warranty
(valid until March 2030), which covers this repair
at no cost to you.
Next steps:

Our service team will contact you within 2 business
days to schedule a service appointment
Please have your VIN (AVTA5-2022-TM-00451) available
when our team calls
If the fault persists after the conditioning cycle,
a cell module replacement will be arranged under warranty

Kind regards,
[Rep Name]
[Rep Title]
AutoVolt Customer Support
[SIGNATURE PLACEHOLDER — rep to complete before sending]


[AGENT NOTES FOR REP — not visible to customer]
Classification: Service
Confidence score: 0.94
Retrieved from: service_bulletins.txt, warranty_policy.txt,
account_profiles.txt
Flags: None
Account matched: Yes — Account 001, Thomas Müller

### Example 2 — Sales Draft
Subject: Re: Interested in upgrading my battery
Dear Sofia,
Thank you for your interest in upgrading your AutoVolt
battery. We would be happy to help you explore your options.
Based on your current PowerCore 60 installed in your
AutoVolt A3, you are eligible to upgrade to the
PowerCore 90. Here is a summary of what this upgrade offers:

Increased range: up to 520 km (vs 350 km currently)
Improved cold weather performance: NMC chemistry
maintains better range at low temperatures
Net upgrade cost: €15,500 (after €3,000 trade-in
credit for your current PowerCore 60)
Installation time: 1 business day

We also noticed your extended warranty eligibility
window closes in September 2025. Adding extended
warranty coverage at this stage would extend your
protection to 12 years at €1,800.
Next steps:

Reply to this email or call us to confirm your interest
Our sales team will arrange a no-obligation consultation
Installation can be scheduled at your convenience

Kind regards,
[Rep Name]
[Rep Title]
AutoVolt Sales Team
[SIGNATURE PLACEHOLDER — rep to complete before sending]

[AGENT NOTES FOR REP — not visible to customer]
Classification: Sales
Confidence score: 0.91
Retrieved from: ev_battery_catalog.txt, pricing_tiers.txt,
account_profiles.txt
Flags: None
Account matched: Yes — Account 002, Sofia Rossi

---

## Error Handling

| Error | Behavior |
|---|---|
| API timeout or failure | Retry up to 3 times (2s/4s/8s backoff), then escalate |
| Draft contains no closing signature | Post-processing check adds `AutoVolt Customer Support` automatically |
| Draft references information not in retrieved context | System prompt prevents this — if detected in review, flag for prompt revision |
| Account profile not found | Draft proceeds without personalization, agent note flags "Account not matched — verify identity" |

---

## Quality Checklist (for rep review)

Before sending, the rep should verify:
- [ ] Customer name is correct
- [ ] Warranty status and dates are accurate
- [ ] Pricing figures match current rate card
- [ ] Next steps are actionable and realistic
- [ ] All [REVIEW] markers have been addressed
- [ ] Signature ends with `AutoVolt Customer Support`
- [ ] Tone is appropriate for the situation

---

## Notes

- The two few-shot examples in the system prompt are
  the single most important factor in draft quality —
  update them if tone or format needs adjustment
- [REVIEW] markers are intentional — they are better
  than hallucinated information and help the rep
  identify gaps quickly
- Draft length target: 150-250 words for service,
  200-300 words for sales — adjust max_tokens if needed
