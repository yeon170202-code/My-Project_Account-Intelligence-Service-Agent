# skills/retrieval_skill.md

## Skill: Knowledge Base Retrieval

**Skill ID:** retrieval_skill
**Version:** 1.0
**Used by:** LangGraph Node 3a (service), Node 3b (sales)
**Last updated:** May 2026

---

## Purpose

Retrieve the most relevant text chunks from the AutoVolt
knowledge base stored in ChromaDB, based on the content
of the incoming customer email and its classification
(service or sales).

This skill ensures the agent always grounds its response
in retrieved company documentation rather than general
LLM knowledge.

---

## How It Works

1. A search query is constructed from the customer email
   content and classification result
2. The query is embedded using the Anthropic embeddings model
3. ChromaDB performs a similarity search against all stored
   chunks and returns the top results
4. Each result includes the text chunk and a similarity score
5. The confidence checker in utils.py evaluates whether
   the top score meets the 0.75 threshold
6. If threshold is met: chunks are passed to the drafting skill
7. If threshold is not met: escalation is triggered

---

## Input

```python
{
  "query": str,          # search query derived from email content
  "classification": str, # "service" or "sales"
  "top_k": int           # number of chunks to retrieve (default: 5)
}
```

---

## Output

```python
{
  "chunks": [
    {
      "text": str,             # retrieved text chunk
      "source": str,           # source document filename
      "similarity_score": float # 0.0 to 1.0
    }
  ],
  "top_score": float,          # highest similarity score
  "confidence_met": bool       # True if top_score >= 0.75
}
```

---

## Document Routing by Classification

| Classification | Documents Searched |
|---|---|
| Service | service_bulletins.txt, warranty_policy.txt, account_profiles.txt |
| Sales | ev_battery_catalog.txt, pricing_tiers.txt, sales_playbook.txt, account_profiles.txt |
| Both paths | account_profiles.txt always included |

---

## Confidence Threshold

- **Threshold:** 0.75 similarity score
- **Above threshold:** retrieval is sufficient, proceed to drafting
- **Below threshold:** retrieval is insufficient, trigger escalation
- **Rationale:** A score below 0.75 indicates the knowledge base
  does not contain content closely matched to the customer query.
  Drafting from low-relevance chunks risks producing inaccurate
  warranty or pricing information.

---

## Error Handling

| Error | Behavior |
|---|---|
| ChromaDB returns zero results | Confidence set to 0.0, escalation triggered immediately |
| ChromaDB connection failure | Exception caught in utils.py, error logged, escalation triggered |
| Query is empty or None | Validation in Node 1 catches this before retrieval is called |

---

## Example Usage

```python
from src.agent import retrieve_context

result = retrieve_context(
    query="My PowerCore 90 shows fault code E204 and range is reduced",
    classification="service",
    top_k=5
)

# Example output:
# {
#   "chunks": [
#     {
#       "text": "BULLETIN SB-002: Fault Code E204 — Cell Imbalance...",
#       "source": "service_bulletins.txt",
#       "similarity_score": 0.91
#     },
#     {
#       "text": "Standard warranty covers BMS failures and capacity loss...",
#       "source": "warranty_policy.txt",
#       "similarity_score": 0.84
#     }
#   ],
#   "top_score": 0.91,
#   "confidence_met": True
# }
```

---

## Notes

- Chunk size is set to 500 tokens with 50 token overlap
  during ingestion — tuned based on retrieval testing
  in Phase 1
- account_profiles.txt is always included in the search
  regardless of classification to enable personalization
- Re-run ingest.py if knowledge base documents are updated