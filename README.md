# AutoVolt Support Intelligence Agent

This project is a PoC for an EV battery after-sales and sales intelligence agent.
It is designed to help a human rep review incoming customer emails, classify them as either service or sales, retrieve the right knowledge base context, and draft an accurate response for manual approval.

The key orchestration layer is `n8n`. It handles email intake and delivery flow, while the Python agent handles validation, classification, retrieval, drafting, and escalation formatting.

## What Happens Where

### n8n

n8n is the workflow orchestrator. It is responsible for:

1. Polling the demo Gmail inbox for new customer emails.
2. Extracting the sender, subject, and body.
3. Sending that payload to the Python agent over HTTP.
4. Receiving the structured response from the agent.
5. Routing the result:
   - draft email for rep review
   - escalation notice for human handling
6. Forwarding or notifying the correct rep inbox if needed.

In other words, n8n is the automation shell around the agent. It does not do the
email reasoning itself. It only moves messages into and out of the Python service.

### Python Agent

The Python code in `src/` performs the intelligence work:

1. Validates the incoming email.
2. Matches the sender against a known account profile.
3. Classifies the request as `service` or `sales`.
4. Retrieves relevant knowledge base chunks from ChromaDB.
5. Checks confidence thresholds.
6. Drafts the customer reply with Anthropic Claude.
7. Produces either a draft response or an escalation notice.

The agent is implemented as a LangGraph flow with these nodes:

`intake -> classify -> retrieve -> draft -> finalize`

If validation, classification, retrieval, or drafting fails confidence checks,
the graph routes to the escalation path instead of guessing.

## Repository Layout

- `src/agent.py` - LangGraph orchestration, HTTP endpoint, CLI entry point
- `src/ingest.py` - knowledge base ingestion into ChromaDB
- `src/utils.py` - shared validation, retry, retrieval, and formatting helpers
- `knowledge_base/` - synthetic AutoVolt reference documents
- `chroma_db/` - local vector store created by ingestion
- `test_emails/` - sample emails for CLI testing
- `sample_outputs/` - example draft outputs
- `skills/` - documentation for the classification, retrieval, and drafting steps
- `docs/stories.md` - development backlog and implementation notes

## Workflow Overview

### 1. Knowledge Base Ingestion

Run `src/ingest.py` to load all synthetic `.txt` files from `knowledge_base/`,
chunk them, embed them with `sentence-transformers/all-MiniLM-L6-v2`, and store
the vectors in local ChromaDB.

This step must be completed before the agent can retrieve context.

### 2. Email Intake

An incoming email arrives in Gmail. n8n polls the inbox, extracts the email
content, and sends this JSON payload to the agent:

```json
{
  "sender": "customer@example.com",
  "subject": "Short subject line",
  "body": "Full email body"
}
```

### 3. Validation and Account Matching

The Python agent first checks:

- body length
- English language detection
- sender match against `knowledge_base/account_profiles.txt`

If any validation fails, the agent returns an escalation notice immediately.

### 4. Classification

The email is classified by Claude into one of two routes:

- `service` for faults, warranty, degradation, repairs, and fault codes
- `sales` for upgrades, pricing, warranty extensions, and product comparisons

If classification confidence is below the configured threshold, the request is
escalated instead of being routed downstream.

### 5. Retrieval

The agent searches only the documents relevant to the classification:

- service path:
  - `service_bulletins.txt`
  - `warranty_policy.txt`
  - `account_profiles.txt`
- sales path:
  - `ev_battery_catalog.txt`
  - `pricing_tiers.txt`
  - `sales_playbook.txt`
  - `account_profiles.txt`

The top retrieval score must meet the retrieval threshold. If it does not, the
agent escalates rather than drafting from weak evidence.

### 6. Drafting

Claude receives:

- the original email
- the retrieved chunks
- the matched account profile

It returns a customer-facing draft plus flags for any missing details that need
rep review. The draft always ends with the generic signature line
`AutoVolt Customer Support` and clear next steps.

### 7. Finalization

The agent returns a structured JSON result that n8n can route on:

- `action: draft`
- `action: escalate`

n8n then decides whether to send the draft to a rep or surface the escalation
notice for manual handling.

## Local Setup

### 1. Create a virtual environment

```bash
python -m venv .venv
.venv\Scripts\activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment variables

Create a `.env` file in the project root with your Anthropic API key:

```env
ANTHROPIC_API_KEY=your_key_here
```

### 4. Build the vector store

```bash
python src/ingest.py
```

### 5. Test the CLI flow

```bash
python src/agent.py test_emails/service_01.txt
```

### 6. Start the HTTP server for n8n

```bash
python src/agent.py --serve
```

The server exposes:

- `GET /healthz`
- `POST /process_email`

## n8n Integration Notes

The expected n8n flow is:

1. Gmail trigger polls for a new message.
2. n8n normalizes the message into `sender`, `subject`, and `body`.
3. n8n sends the payload to `POST /process_email`.
4. The Python agent returns a structured response.
5. n8n branches on `action`.
6. Drafts are sent to the relevant rep for review.
7. Escalations are sent to a human rep with the original email attached.

This separation keeps orchestration in n8n and decision-making in Python.

## Confidence and Escalation Rules

The agent is intentionally conservative.

- Classification confidence below `0.80` escalates.
- Retrieval similarity below `0.75` escalates.
- Empty, non-English, or unmatched emails escalate immediately.
- API failures retry first, then escalate if all retries fail.

The system is designed to avoid guessing when the knowledge base does not provide
enough support.

## Example Output

For a successful run, the agent returns:

- subject line for the reply
- full draft body
- agent notes with classification confidence, retrieval score, sources used, and
  account match

For an escalation, it returns:

- a human review notice
- the reason for escalation
- the original email
- suggested next steps for the rep

## Documentation

- `AGENTS.md` defines the agent behavior, constraints, and output formats.
- `skills/classification_skill.md` explains routing logic.
- `skills/retrieval_skill.md` explains the RAG lookup.
- `skills/drafting_skill.md` explains draft generation rules.

## Notes

This is a synthetic PoC. The knowledge base documents, account profiles, and test
emails are fictional and exist only to demonstrate the workflow.
