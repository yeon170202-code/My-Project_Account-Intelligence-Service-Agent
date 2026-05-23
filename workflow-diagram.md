# AutoVolt Support Intelligence Agent — Workflow Diagrams

These four diagrams cover the same system at decreasing zoom levels:

1. **End-to-end request lifecycle** — what happens from "customer hits
   send" to "rep hits reply".
2. **Intake + classification sequence** — the gates that decide whether
   the email is processed at all, and whether it is routed as service
   or sales.
3. **Retrieve + draft pipeline** — the RAG layer and the drafting
   layer, including the fault-code force-injection path.
4. **C4 container view** — the named components and where they live
   (browser? n8n? Python? external?).

All blocks render in any Mermaid-aware viewer (GitHub, GitLab, Notion
via `/mermaid`, VS Code with the *Markdown Preview Mermaid Support*
extension, [mermaid.live](https://mermaid.live) for PNG/SVG export).

---

## 1. End-to-end request lifecycle (flowchart)

```mermaid
flowchart TD
    A([Customer]) -->|sends email| GM[Gmail inbox<br/>AutoVolt support]
    GM -->|n8n polls every 5 min| N1[n8n: Gmail Trigger]
    N1 -->|extract sender, subject, body| N2[n8n: Normalize payload]
    N2 -->|POST /process_email| P1[Python agent<br/>FastAPI :8000]

    P1 --> L1[node_intake]
    L1 --> V1{Body ≥ 10 chars?<br/>Language = English?<br/>Sender ∈ account_profiles?}
    V1 -->|No| ESC[node_finalize:<br/>escalation packet]
    V1 -->|Yes| L2[node_classify]

    L2 --> CC{Known fault code in body<br/>AND account matched?}
    CC -->|Yes| SH[shortcut:<br/>classification = service<br/>confidence = 0.99]
    CC -->|No| CL[Anthropic Claude<br/>CLASSIFY_SYSTEM prompt<br/>cached · JSON schema]
    CL --> V2{confidence ≥ 0.80<br/>and label ∈ {service, sales}?}
    V2 -->|No| ESC
    V2 -->|Yes| SH
    SH --> L3[node_retrieve]

    L3 --> CH[(ChromaDB<br/>scoped to service vs sales<br/>source-set filter)]
    CH --> FI[Force-inject<br/>exact bulletin chunks<br/>for any fault codes]
    FI --> V3{top similarity ≥ 0.75?}
    V3 -->|No| ESC
    V3 -->|Yes| L4[node_draft]

    L4 --> DR[Anthropic Claude<br/>DRAFT_SYSTEM prompt<br/>cached · JSON schema]
    DR --> L5[node_finalize]
    L5 --> OUT[Structured JSON<br/>action: draft | escalate]
    ESC --> OUT

    OUT --> N3[n8n: branch on action]
    N3 -->|service draft| RP1[Service rep inbox]
    N3 -->|sales draft| RP2[Sales rep inbox]
    N3 -->|escalation / Platinum tier| RP3[KAM / senior rep inbox]
    RP1 --> REV([Rep reviews · edits · sends])
    RP2 --> REV
    RP3 --> REV
    REV -->|approved reply via Gmail API| A

    style A fill:#E6F1FB,stroke:#378ADD,color:#0C447C
    style CL fill:#FAEEDA,stroke:#BA7517,color:#633806
    style DR fill:#FAEEDA,stroke:#BA7517,color:#633806
    style CH fill:#E1F5EE,stroke:#1D9E75,color:#085041
    style ESC fill:#FCEBEB,stroke:#E24B4A,color:#791F1F
    style OUT fill:#E1F5EE,stroke:#1D9E75,color:#085041
    style SH fill:#F3E8FB,stroke:#7C3AED,color:#4C1D95
```

The three escalation arrows all converge on the same `node_finalize`
escalation packet — failing any one of the three gates (intake,
classify, retrieve) produces the same structured `action: escalate`
payload for n8n to route.

---

## 2. Intake + classification sequence

```mermaid
sequenceDiagram
    actor Customer
    participant Gmail
    participant n8n
    participant API as FastAPI :8000
    participant Intake as node_intake
    participant Profiles as account_profiles.txt
    participant Classify as node_classify
    participant Claude as Anthropic API

    Customer->>Gmail: Send email
    Gmail-->>n8n: Polled message (every 5 min)
    n8n->>n8n: Normalize → {sender, subject, body}
    n8n->>API: POST /process_email
    API->>Intake: invoke graph

    Intake->>Intake: validate body length ≥ 10
    Intake->>Intake: detect language == English
    Intake->>Profiles: lookup by sender email
    alt Sender unknown
        Profiles-->>Intake: no match
        Intake-->>API: escalation (account not found)
    else Sender matched
        Profiles-->>Intake: account profile (raw text + metadata)
        Intake->>Classify: pass account
        Classify->>Classify: extract_fault_codes(subject + body)
        alt Fault code present AND account matched
            Note over Classify: shortcut — no Claude call
            Classify-->>API: classification=service · conf=0.99
        else No fault code shortcut
            Classify->>Claude: CLASSIFY_SYSTEM (cached) + email<br/>JSON schema enforced
            Claude-->>Classify: {classification, confidence, reasoning}
            alt confidence < 0.80
                Classify-->>API: escalation (low confidence)
            else confidence ≥ 0.80
                Classify-->>API: classification + confidence + reasoning
            end
        end
    end
```

Two gating conditions live here:

- **Account match.** If the sender does not appear in
  `knowledge_base/account_profiles.txt`, the agent escalates rather
  than draft against an unverified identity (this is why
  `service_06.txt` and `sales_04.txt` escalate).
- **Confidence threshold.** A classifier reply with confidence below
  `0.80` (constant `CLASSIFICATION_THRESHOLD` in `src/utils.py`)
  escalates instead of proceeding to retrieval.

---

## 3. Retrieve + draft pipeline

```mermaid
sequenceDiagram
    participant Retrieve as node_retrieve
    participant Chroma as ChromaDB (local)
    participant Bulletins as service_bulletins.txt
    participant Draft as node_draft
    participant Claude as Anthropic API
    participant Finalize as node_finalize

    Note over Retrieve: Source-set is set by classification:<br/>service → bulletins + warranty + accounts<br/>sales → catalog + pricing + playbook + accounts

    Retrieve->>Retrieve: build_retrieval_query(email, account, classification)
    Retrieve->>Chroma: similarity_search_with_score(<br/>query, k=5,<br/>filter={"source": {"$in": [...]}})
    Chroma-->>Retrieve: top-5 chunks + scores

    opt Service path with fault code
        Retrieve->>Bulletins: load_exact_service_bulletins(fault_codes)
        Bulletins-->>Retrieve: matching bulletin chunks (e.g. SB-002, SB-005)
        Retrieve->>Retrieve: force-inject into top of chunk list
    end

    alt top similarity < 0.75
        Retrieve->>Finalize: escalation (weak retrieval)
    else top similarity ≥ 0.75
        Retrieve->>Draft: chunks + account profile + classification
        Draft->>Claude: DRAFT_SYSTEM (cached) +<br/>retrieved chunks (with source · score) +<br/>account profile + customer email<br/>JSON schema enforced
        Claude-->>Draft: {subject, body, flags}
        Draft->>Draft: ensure signature ("AutoVolt Customer Support")
        Draft->>Finalize: full draft
    end

    Finalize->>Finalize: assemble {action, classification, subject, body,<br/>sender_email, message_id, thread_id, agent_notes, escalation}
    Note over Finalize: agent_notes carries classification_confidence,<br/>top_retrieval_score, sources_used, flags,<br/>account_matched, retrieval_debug, retrieval_query
```

Two things to call out:

- **Source-set scoping is enforced at retrieval, not in the prompt.**
  ChromaDB receives a `filter={"source": {"$in": [...]}}` clause, so
  the draft node never sees the sales playbook when handling a fault
  report (and vice versa).
- **The fault-code force-injection is the safety net for CRITICAL
  bulletins.** SB-005 (E501, vehicle inoperable, 48-hour target) is
  inserted into the top of the chunk list regardless of how vector
  search ranked it semantically.

---

## 4. C4 container view

```mermaid
graph TB
    subgraph Customer["📧 Customer (external)"]
        Cust["Customer mailbox<br/>(any email client)"]
    end

    subgraph GmailBox["☁️ Gmail · OAuth2 (external)"]
        Inbox["AutoVolt support inbox<br/>polled every 5 min"]
    end

    subgraph Orchestration["🔀 n8n — orchestration"]
        Trig["Gmail Trigger node"]
        Norm["Normalize node<br/>→ {sender, subject, body}"]
        HTTP["HTTP Request node<br/>POST /process_email"]
        Branch["Branch on action<br/>(draft | escalate)"]
        Out["Gmail node<br/>route reply to rep"]
    end

    subgraph Agent["🐍 Python agent · FastAPI :8000 · LangGraph"]
        Intake["node_intake<br/>validate + account match"]
        Classify["node_classify<br/>fault-code shortcut OR LLM"]
        Retrieve["node_retrieve<br/>scoped vector search"]
        DraftN["node_draft<br/>structured email"]
        Finalize["node_finalize<br/>JSON for n8n"]
    end

    subgraph LocalStores["💾 Local stores"]
        KB["knowledge_base/<br/>6 synthetic .txt files"]
        Chroma[("ChromaDB<br/>collection: autovolt_kb<br/>embeddings: MiniLM-L6-v2")]
        Logs["logs/<br/>agent_runs.log · errors.log"]
    end

    subgraph ExternalAPIs["☁️ External APIs"]
        Anthropic["Anthropic API<br/>claude-opus-4-7<br/>cached system prompts<br/>JSON schema output"]
    end

    subgraph Reps["👥 Internal reviewers"]
        SR["Service rep"]
        SLR["Sales rep"]
        KAM["Key account manager<br/>(Platinum / escalation)"]
    end

    Cust -->|sends email| Inbox
    Inbox -->|OAuth2| Trig
    Trig --> Norm
    Norm --> HTTP
    HTTP -->|HTTPS| Intake
    Intake --> Classify
    Classify --> Retrieve
    Retrieve --> DraftN
    DraftN --> Finalize

    Classify -->|cache-hit prompt| Anthropic
    DraftN -->|cache-hit prompt| Anthropic
    Retrieve -->|similarity_search<br/>+ source filter| Chroma
    KB -->|src/ingest.py| Chroma
    Intake -.->|append| Logs
    Finalize -.->|append| Logs

    Finalize --> HTTP
    HTTP --> Branch
    Branch -->|service draft| SR
    Branch -->|sales draft| SLR
    Branch -->|escalation /<br/>Platinum case| KAM
    SR -->|review · edit · send| Out
    SLR -->|review · edit · send| Out
    KAM -->|review · edit · send| Out
    Out -->|reply via Gmail API| Cust

    style Agent fill:#E6F1FB,stroke:#378ADD,color:#0C447C
    style ExternalAPIs fill:#FAEEDA,stroke:#BA7517,color:#633806
    style LocalStores fill:#E1F5EE,stroke:#1D9E75,color:#085041
    style Orchestration fill:#F3E8FB,stroke:#7C3AED,color:#4C1D95
    style GmailBox fill:#FFF7E6,stroke:#D97706,color:#7C2D12
    style Customer fill:#FCEBEB,stroke:#E24B4A,color:#791F1F
    style Reps fill:#EAF6E1,stroke:#3F8E29,color:#1F4A12
```

What the container view makes explicit:

- **No database.** The PoC has no PostgreSQL / SQLite / Redis.
  ChromaDB is the only persistent store, and it holds vectorized KB
  chunks, not application state.
- **No queue.** The agent is synchronous over HTTP. n8n's HTTP Request
  node waits for the LangGraph run to complete before branching. The
  `with_retry` helper handles Anthropic API transient errors (3
  attempts, 2s/4s/8s backoff) inside that single HTTP call.
- **Two cache surfaces.** Anthropic prompt caching (`cache_control:
  ephemeral` on `CLASSIFY_SYSTEM` and `DRAFT_SYSTEM`) cuts repeated
  prompt cost; ChromaDB caches embeddings on disk so re-ingestion is
  only needed when the KB itself changes.
- **Human-in-the-loop is part of the architecture, not an
  afterthought.** Every customer-facing reply flows through one of the
  three rep boxes before Gmail sees it.

---

## Usage notes

- **GitHub / GitLab**: paste blocks as-is into any `.md` file — they
  render automatically.
- **Notion**: use the `/mermaid` block type.
- **VS Code**: install the *Markdown Preview Mermaid Support*
  extension.
- **Export to PNG / SVG**: paste any block into
  [mermaid.live](https://mermaid.live) and export from the toolbar.
- **Customise colours**: edit the `style …` lines at the bottom of
  each diagram. Hex codes and named CSS colours both work.
- **Keep this in sync with the code.** The node names (`node_intake`,
  `node_classify`, `node_retrieve`, `node_draft`, `node_finalize`),
  thresholds (`0.80` classify, `0.75` retrieve), and the source-set
  membership (which files belong to "service" vs "sales") all come
  from `src/agent.py` and `src/utils.py`. If any of those change,
  update the diagrams in the same commit.
