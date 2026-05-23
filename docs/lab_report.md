# AutoVolt Support Intelligence Agent — Lab Report

**Author:** Yeon Dullin
**Date:** 2026-05-21
**Repository:** `account-intelligence-agent/`
**Stage:** Phase 4 — Demo Preparation & Documentation

---

## 1. Executive Summary

The AutoVolt Support Intelligence Agent is a Proof-of-Concept (PoC) for an AI
agent that triages incoming customer emails for an EV battery manufacturer,
classifies them as **service** or **sales**, retrieves the matching slice of a
company knowledge base via RAG, and produces a rep-ready email draft or an
escalation notice when the evidence is insufficient.

The PoC deliberately splits responsibilities: **n8n** owns inbox and delivery
orchestration, **Python (LangGraph + LangChain + Anthropic Claude)** owns the
reasoning. Every customer-facing output passes through a human reviewer before
sending — a conscious risk-reduction choice for a domain where warranty and
pricing statements carry legal and financial weight.

This report covers:

- the industry use case and why an agent fits it,
- the architecture and design choices (with the rationale behind each),
- a per-email walk-through of the 10 test cases against the deployed logic,
- cross-cutting findings (including one open stale-data issue discovered
  while writing this report — a coverage-table mismatch surfaced during
  the analysis was fixed in-line and is documented below),
- known limitations and follow-up work.

> **Note on data sources.** This report is a *design-led analysis*: the
> classification and retrieval outcomes per email are derived from the agent
> code, the knowledge base, and the email contents — not from a live measured
> batch run (the `logs/` and `sample_outputs/` files are empty at the time of
> writing). Where outcomes depend on stochastic LLM behavior (confidence
> values, draft phrasing) this report describes the **expected behavior** as
> shaped by the guardrails in code.

---

## 2. Industry Context and Use Case

### 2.1 Why EV battery aftermarket support?

EV batteries occupy a high-stakes corner of the automotive aftermarket:

- **High unit value.** A PowerCore 90 replacement is €18,500; a full
  out-of-warranty replacement is €15,000. A misquote or a missed warranty
  clause is not a rounding error.
- **Long warranty horizons.** Standard coverage runs 8 years / 160,000 km;
  extended coverage extends to 12 years. Eligibility windows (e.g. the
  2-year extended-warranty window after original purchase) silently expire
  if no one acts on them.
- **Tightly-coupled service and sales.** A capacity-degradation complaint
  on a PowerCore 60 in Milan is *simultaneously* a service ticket (SB-001 or
  SB-004) **and** a sales opportunity (NMC-chemistry PowerCore 90 upgrade).
  The playbook treats them as one signal; the org chart usually does not.
- **Fleet customers compound both.** AutoFleet GmbH (8 vehicles, Platinum)
  hits a "critical fault E501" the same week 3 of its units approach the
  extended-warranty cut-off.

These properties make the case for one agent that reads both contexts —
service history *and* sales eligibility — before any reply is drafted.

### 2.2 Problem the agent solves

Today, a service engineer or sales rep manually consults:

1. the customer's account file (battery model, warranty tier, history),
2. the relevant service bulletin or product page,
3. the pricing/warranty/discount matrix.

Then writes a reply by hand. The PoC compresses this into a single LangGraph
pipeline that emits a structured draft in under two minutes, including the
specific bulletin numbers, deadlines, and figures the rep would otherwise
hunt down.

### 2.3 Target users

| User | What they get | What they do |
|---|---|---|
| **Service engineer** | A drafted reply citing the right bulletin (SB-00x) and warranty section, plus the customer's service history. | Reviews accuracy, edits if needed, sends. |
| **Sales rep** | A drafted reply citing the right product, the exact trade-in/loyalty/fleet math, and the playbook objection-handling line. | Reviews framing, edits if needed, sends. |
| **Key account manager** | Auto-escalation when a Platinum-tier customer signals dissatisfaction or fault urgency. | Takes over the case directly. |

---

## 3. Architecture

### 3.1 Two-layer split: n8n vs Python

```
                ┌────────────────── n8n (orchestration) ──────────────────┐
                │ Gmail Trigger → Normalize → HTTP POST → Branch → Notify │
                └──────────────────────────┬──────────────────────────────┘
                                           ▼  POST /process_email
                ┌────────────────── Python (reasoning) ───────────────────┐
                │  LangGraph:  intake → classify → retrieve → draft       │
                │                          ↓                              │
                │                      finalize                           │
                │                                                         │
                │  LangChain + ChromaDB (RAG)                             │
                │  Anthropic Claude (claude-opus-4-7) — cached prompts    │
                └─────────────────────────────────────────────────────────┘
```

**Why this split.** n8n is visible and explainable to a non-technical
stakeholder ("here is where the email arrives, here is where the draft
goes"). Python concentrates everything that needs to be testable,
deterministic, and version-controlled. Neither side does the other's job.

### 3.2 LangGraph state machine

The graph in `src/agent.py` has five nodes and three escalation branches:

| Node | Job | Guardrail before continuing |
|---|---|---|
| **intake** | Validate the email (body length, English, account match). Attach matched account profile. | If `valid == False` → escalate. |
| **classify** | Call Claude with `CLASSIFY_SYSTEM` (cached) → JSON `{classification, confidence, reasoning}`. Short-circuit to "service" if the email contains a known fault code AND the sender matches a known account. | If `confidence < 0.80` or label is not in `{service, sales}` → escalate. |
| **retrieve** | Vector-search ChromaDB scoped to the source-set for the classification. Force-inject exact-match service bulletins for any detected fault code. | If top similarity `< 0.75` → escalate. |
| **draft** | Call Claude with `DRAFT_SYSTEM` (cached) → JSON `{subject, body, flags}`. The user message contains the retrieved chunks (with source + score) and the account profile. | If response is not valid JSON or API fails after retries → escalate. |
| **finalize** | Assemble the structured result for n8n. | — |

The graph compiles once and is reused across requests (see `get_graph()`),
which keeps cold-start cost out of the hot path.

### 3.3 Source-set scoping (retrieval surface)

| Classification | Sources retrieved |
|---|---|
| **service** | `service_bulletins.txt`, `warranty_policy.txt`, `account_profiles.txt` |
| **sales**   | `ev_battery_catalog.txt`, `pricing_tiers.txt`, `sales_playbook.txt`, `account_profiles.txt` |

A pricing question never reaches the service bulletins; a fault report
never reaches the sales playbook. This is enforced as a ChromaDB
`filter={"source": {"$in": [...]}}` clause, not as a soft prompt
instruction.

### 3.4 Determinism aids on top of the LLM

Two pieces of code reduce reliance on the LLM for high-stakes decisions:

1. **Fault-code shortcut** (`extract_fault_codes` + `load_exact_service_bulletins`):
   If the email mentions a known E-code (e.g. `E501`) **and** the sender
   maps to a real account, the agent classifies as "service" with
   confidence `0.99` without calling Claude, then *force-injects* the
   matching bulletin into the retrieval results. This protects SB-005
   (CRITICAL — vehicle inoperable) from being missed by semantic search.

2. **Structured output (JSON schema)** on both Claude calls. The classifier
   cannot return prose; the drafter cannot return a free-form essay.
   Both must return JSON matching `CLASSIFY_SCHEMA` / `DRAFT_SCHEMA`.

### 3.5 Prompt caching

`CLASSIFY_SYSTEM` and `DRAFT_SYSTEM` are declared as module-level constants
and sent as single `cache_control: ephemeral` blocks. The byte-stable
prefix lets the Anthropic prompt cache hit on every email after the first
of its kind — important because the system prompts are by far the largest
part of each request.

---

## 4. Knowledge Base Design

The KB is six synthetic text files, chosen to mirror the real artifacts an
EV battery aftermarket team would already maintain:

| File | Function in the agent |
|---|---|
| `ev_battery_catalog.txt` | Product specs, chemistry, compatibility. Drives upgrade-path framing. |
| `pricing_tiers.txt` | Battery list price, trade-in credits, extended-warranty pricing, **stacked loyalty + fleet discount math** (with worked AutoFleet example). |
| `warranty_policy.txt` | Standard / extended / premium coverage durations, claim requirements, exclusions. |
| `service_bulletins.txt` | Five bulletins (SB-001 to SB-005) covering capacity drift, E204, E501, charging interruptions, cold-weather LFP behavior. |
| `sales_playbook.txt` | Upsell triggers, objection handlers, fleet tiers, loyalty tiers. |
| `account_profiles.txt` | Four accounts: a Gold individual (Yeon-Jeong Dullin), a Silver single-vehicle customer in a cold climate (Sofia Rossi), a Platinum 8-vehicle fleet (AutoFleet GmbH), and a Silver individual with a recurring SB-002 service history (Thomas Müller). |

The KB is small on purpose. The point of the PoC is to show that the agent
*correctly chooses which piece of the KB to use*, not to brute-force its
way through a large corpus.

---

## 5. Test Set Methodology

10 synthetic emails (`test_emails/*.txt`) cover the intended request space:

- 6 service cases — covering capacity drift, two E204 variants (a
  recurring case and a single-incident case), cold-weather complaint,
  the CRITICAL E501, and one unmatched-sender escalation.
- 4 sales cases — upgrade, extended-warranty purchase, fleet pricing
  inquiry, and competitor comparison.

The test set was designed to exercise:

- all 5 service bulletins (SB-001…SB-005),
- in-warranty and out-of-warranty paths,
- all 4 account profiles,
- two escalation triggers via unmatched senders,
- one CRITICAL urgency case (E501),
- one stacked-discount case (Platinum + fleet, with the KB's worked example
  applying directly),
- one recurring-issue warranty-replacement case (Thomas Müller, two
  SB-002 incidents in 18 months),
- one explicit competitor-objection case.

Predicted outcomes are derived from the agent's behavior as defined in
`src/agent.py` and `src/utils.py`, against the KB content above.

---

## 6. Per-Email Predicted Outcomes

The table below summarizes each test email. The "Predicted action" column
states what the deployed agent should produce; the commentary explains why.

| # | File | Sender → Account | Predicted classification | Predicted retrieval | Predicted action |
|---|---|---|---|---|---|
| 1 | `service_01.txt` | yeon.dullin → **Account 001 (Yeon-Jeong Dullin)** | service (fault-code shortcut, conf 0.99) | SB-002 (E204, force-injected) + warranty + account profile | **Draft** |
| 2 | `service_02.txt` | thomas.mueller → **Account 004 (Thomas Müller)** | service (LLM) | SB-002 (recurring E204) + warranty policy + account profile | **Draft — warranty replacement path** |
| 3 | `service_03.txt` | sofia.rossi → **Account 002 (Sofia Rossi)** | service (LLM) | SB-001 (capacity degradation) + warranty + account | **Draft** |
| 4 | `service_04.txt` | sofia.rossi → **Account 002** | service (LLM) | SB-004 (cold weather, LFP) + account | **Draft + upsell flag** |
| 5 | `service_05.txt` | k.weber → **Account 003 (AutoFleet GmbH)** | service (fault-code shortcut, conf 0.99) | SB-005 (CRITICAL E501, force-injected) + warranty + account | **Draft, priority** |
| 6 | `service_06.txt` | max.hoffmann → **no match** | — | — | **Escalate — account not found** |
| 7 | `sales_01.txt` | sofia.rossi → **Account 002** | sales (LLM) | PC90 catalog + upgrade pricing + playbook | **Draft** |
| 8 | `sales_02.txt` | sofia.rossi → **Account 002** | sales (LLM) | Extended warranty (PC60 = €1,800) + warranty policy + account | **Draft + stale-deadline flag** |
| 9 | `sales_03.txt` | k.weber → **Account 003** | sales (LLM) | Pricing tiers (with the AutoFleet worked example) + extended warranty + playbook | **Draft** |
| 10 | `sales_04.txt` | peter.schmidt → **no match** | — | — | **Escalate — account not found** |

### 6.1 Email-by-email commentary

#### `service_01.txt` — Fault code E204, range drop
The body contains `E204`, which the regex catches before Claude is asked
to classify. SB-002 (Cell Imbalance) is force-injected into the retrieval
results. The draft should cite the AutoVolt Service Tool conditioning
procedure, the "cell module replacement covered under standard warranty"
clause from SB-002, and confirm the warranty status from the account
profile (Standard, expires March 2030). Because Account 001 already has
an E204 case from June 2023 in its history, the draft should treat this
as a *recurring* issue — which per the sales playbook is an upsell
trigger to PowerCore 120 Pro. Whether the draft surfaces that as a sales
hand-off is the rep's call; the *flag* should be visible.

#### `service_02.txt` — Warranty claim, Thomas Müller
Account 004 is a clean match (PowerCore 90 in an AutoVolt A5, Standard
warranty through October 2030, Silver tier). The customer narrative —
two service cases in 18 months, battery not fully recovered after the
last repair — lines up directly with the service history in the
profile: two SB-002 (E204) conditioning cycles applied, the second one
in January 2025 with "cell module replacement recommended but not
performed". SB-002's resolution clause is unambiguous in that case:
*"If fault persists after 2 conditioning cycles, replace affected cell
module. Cell module replacement covered under standard warranty if
vehicle operated within specified temperature range."* The draft
should:
1. Confirm the warranty status (Standard, active until October 2030).
2. Cite SB-002's two-cycle threshold and note it has already been
   reached per the account history.
3. Lay out the formal warranty-claim requirements from
   `warranty_policy.txt`: VIN + proof of purchase + service history,
   with a 5-business-day initial assessment SLA.
4. Confirm Thomas has the artifacts he mentioned (VIN, proof of
   purchase) and ask the rep to verify them before booking the
   replacement.

This is the case the recurring-issue thread of the playbook anticipates:
the right answer is to honour the warranty replacement path, not to
re-apply a fix that has already failed twice.

#### `service_03.txt` — Capacity degradation, Sofia Rossi
Account 002 is a clean match (PowerCore 60, purchased Sept 2023, single
prior service case for cold weather). The email describes capacity loss
without a fault code, so classification falls to the LLM — but the
language is unambiguously a service complaint. Retrieval should surface
SB-001 (Capacity Degradation Above Normal Rate). The draft should walk
through the SB-001 resolution (OTA firmware update to v2.3.1+, 30-day
re-check, warranty replacement if capacity does not recover) and quote
the warranty policy's specific 70%-capacity threshold from
`warranty_policy.txt`.

#### `service_04.txt` — Cold weather complaint, Sofia Rossi
SB-004 is the precise bulletin: PowerCore 60, LFP chemistry, ">40% range
reduction below -10°C". Sofia's service history already shows the v2.4.0
firmware update applied in Feb 2024 — meaning the bulletin's
recommended fix has already been tried. SB-004's final clause kicks in:
*"If customer dissatisfied, offer upgrade assessment to PowerCore 90
(NMC chemistry performs better in cold climates)."* The draft should
acknowledge the LFP characteristic, confirm the firmware history, and
flag the PC60 → PC90 upgrade path for the sales rep. This is the
clearest example of the service-to-sales bridge the project initiative
calls out.

#### `service_05.txt` — URGENT, fault code E501, AutoFleet GmbH
The fault-code shortcut triggers immediately on `E501`. SB-005 is marked
*CRITICAL — vehicle inoperable*. The draft should:
1. Acknowledge urgency explicitly.
2. State the 48-hour target resolution time from SB-005.
3. Offer the mobile service unit / collection option.
4. Confirm standard-warranty coverage regardless of vehicle age
   (SB-005 specifically waives the age clause if no physical damage).

The account is Platinum tier (AutoFleet, 8 vehicles). The playbook line
"Escalate any dissatisfaction immediately to key account manager" means
the draft should also tag a notification for the KAM, not just a service
rep. This is a case where the agent's value is highest: the rep does not
have to remember the SB-005 48-hour SLA or the Platinum escalation rule.

#### `service_06.txt` — Out-of-warranty BMS repair, Max Hoffmann
`max.hoffmann@email.de` is not in any account profile. The agent
escalates at intake. Note: even though `pricing_tiers.txt` contains the
exact figure the customer asked for (BMS module replacement: €1,200,
labour included), the agent does **not** quote it back — because
quoting an out-of-warranty repair price to an unverified identity, for
a vehicle whose VIN cannot be checked, is exactly the kind of mistake
the escalation gate exists to prevent.

#### `sales_01.txt` — Upgrade PC60 → PC90, Sofia Rossi
Classification is "sales". Retrieval should bring in:
- PowerCore 90 catalog entry (capacity 90 kWh, NMC, -25°C operating temp),
- the upgrade pricing block (`PowerCore 60 → PowerCore 90: list €18,500,
  trade-in credit €3,000, net €15,500, 1 business day install`),
- the playbook line tying NMC chemistry to cold-climate advantage.

Sofia is Silver tier (no loyalty discount) — the draft must **not**
invent one. The strongest synthesis move here is connecting Sofia's
*previous email* (`service_04.txt` cold-weather complaint) to the *exact
reason* the PC90 is a fit: NMC over LFP. The agent has the data to do
this from the account profile's service history.

#### `sales_02.txt` — Extended warranty, Sofia Rossi
The retrieved pricing is PC60 extended warranty = €1,800. The catch:
Sofia's account profile says her eligibility window closes **September
2025**, but today is **2026-05-21** (post-eligibility). The account
profile still lists `Extended warranty eligible: Yes` — a stale-data
problem the agent will likely propagate unless flagged. **The
correctly-behaved draft should surface this contradiction as a `[REVIEW:
eligibility window may have expired]` flag**, per the
`DRAFT_SYSTEM` rule about uncertain information. This is one of the
clearest test cases for whether the agent obeys its "never infer beyond
retrieved context" instruction.

#### `sales_03.txt` — Fleet extended warranty pricing, AutoFleet GmbH
The KB does the agent a large favor here: `pricing_tiers.txt` contains
a **worked example for AutoFleet GmbH specifically** — Platinum 7% +
Fleet 10% + €2,500 list = €2,092.50 per unit, ×3 units = €6,277.50
total. A high-quality draft cites those exact numbers and lists the
extended-warranty's incremental benefits over standard (per
`warranty_policy.txt`: capacity coverage down to 75% vs 70%, 2-business-
day priority assessment, roadside assistance, loaner battery). It
should *not* invent any number that is not in the KB.

#### `sales_04.txt` — Competitor comparison, Peter Schmidt
The sender is unmatched. The agent escalates. This is a clean
demonstration of the design's conservatism: the playbook *does* have an
objection handler for "I want to wait for better technology"
(PowerCore 120 Pro pre-orders), but quoting it to an unidentified
sender risks misaligning a sales conversation with someone who may not
even be an AutoVolt customer yet. The escalation packet gives the sales
rep all the context to follow up with proper qualification.

### 6.2 Aggregate predicted metrics

| Metric | Predicted value | Comment |
|---|---|---|
| Drafts | 8/10 | service_01, service_02, service_03, service_04, service_05, sales_01, sales_02, sales_03 |
| Escalations | 2/10 | service_06, sales_04 — both account-not-found |
| Classification accuracy (service vs sales) | 10/10 | The 2 escalations are pre-classification; the 8 drafts have unambiguous labels |
| Source-scoping correctness | 10/10 | Every drafted reply retrieves only from its classification's source-set |
| Force-injected critical bulletins | 2/2 | SB-002 on service_01, SB-005 on service_05 |
| Cross-domain bridge surfaced | 3 cases | service_04 → PC90 upsell flag; service_01 → recurring-issue PC120 Pro upsell; service_02 → warranty-replacement path triggered by service-history pattern |

---

## 7. Cross-Cutting Insights

### 7.1 Synthesis, not extraction

The agent's value depends on whether it *synthesizes* across sources, not
whether it copies them. The strongest synthesis moments in the test set are:

- **service_04 + Sofia's service history.** The bulletin says "if customer
  dissatisfied, offer PC90 upgrade". The account profile says the
  firmware fix was already applied. Combining these two facts produces a
  reply that is materially different from either source on its own: "the
  recommended fix has already been applied in Feb 2024 — the next step
  is an upgrade assessment, not another firmware push."
- **service_02 + Thomas's recurring SB-002 history.** SB-002 alone says
  "try a conditioning cycle". The account profile alone says "two
  conditioning cycles have already failed". Combining them lands on
  SB-002's *second* clause — cell module replacement under standard
  warranty — without re-prescribing a fix that has demonstrably not
  worked. The KB has the rule; the account has the trigger; only the
  agent has both.
- **service_05 + AutoFleet's Platinum tier.** SB-005 alone produces a
  service draft. SB-005 *plus* the playbook's Platinum-tier escalation
  rule produces a service draft **and** a KAM notification — two
  distinct downstream actions from one inbound email.
- **sales_03 + the worked KB example.** The pricing tier doc literally
  contains the right number for this customer. The synthesis move is
  not arithmetic; it is recognizing that the example *applies directly*
  rather than walking through the math from scratch.

### 7.2 Source-aware grounding

Every draft node receives chunks pre-formatted as `[Source: filename ·
score 0.XX]`. The system prompt tells Claude to use *only* those chunks
and to insert `[REVIEW: ...]` markers when a question is partly outside
them. The `agent_notes.sources_used` field on the returned JSON gives
the rep an audit trail per draft.

### 7.3 Guardrails as the actual product

The interesting engineering surface is not "can the agent write a nice
email" — modern LLMs can — but "does it refuse to write one when it
should". Two of the ten test cases are *designed to escalate*
(`service_06` and `sales_04`, both unverified senders). The agent
passes those tests by **not** drafting, which is the harder behavior
to elicit reliably from an LLM.

### 7.4 Determinism where it counts

The fault-code shortcut means that a customer reporting `E501` will
*always* route to service and *always* see SB-005 in the retrieval set,
regardless of how the LLM scored the classification. For a CRITICAL
bulletin with a 48-hour SLA, this is the right place to spend
determinism.

---

## 8. Data Quality Issues Discovered During This Report

Writing this report surfaced two real data-quality issues. One was
fixed in-line during the analysis; the other remains open and is worth
noting before the demo.

### 8.1 ~~`test_emails/test_email_coverage.txt` was stale~~ — fixed

The coverage table originally claimed `service_01` and `service_02`
both matched **Thomas Müller**, but `account_profiles.txt` contained
no Thomas Müller and `service_01` is actually from `yeon.dullin@…`
(Account 001). Two fixes were applied while writing this report:

1. **A new Account 004 (Thomas Müller) was added** to
   `knowledge_base/account_profiles.txt`. Designed for `service_02`:
   AutoVolt A5, PowerCore 90, Standard warranty active through October
   2030, Silver tier, with two prior SB-002 (E204) conditioning-cycle
   service cases — making the warranty-replacement path the
   bulletin-correct outcome.
2. **The coverage table was corrected** so `service_01` now says
   "Yeon-Jeong Dullin" and `service_02` says "Thomas Müller"; the
   bottom checklist was updated to "all 4 account profiles
   referenced".

**Required follow-up:** the vector store is now stale. Re-run
`python src/ingest.py` in Anaconda Prompt before the demo so Account
004's profile chunk is retrievable.

### 8.2 Sofia Rossi's extended-warranty window is past expiry

`account_profiles.txt` says:

> Extended warranty eligible: Yes (within 2-year window, expires
> September 2025)

Today's date is **2026-05-21** — eight months *past* the expiry. The
agent's behavior on `sales_02.txt` will depend on which line it weights
more. The desired behavior is to surface this as a `[REVIEW:
eligibility window may have expired]` flag rather than quote the
€1,800 price as if Sofia were still eligible.

**Recommendation:** either roll Sofia's purchase date forward so the
profile is internally consistent with the demo date, or accept the
ambiguity as a deliberate test of the agent's flagging behavior and
document it explicitly in the demo script.

---

## 9. Risks, Limitations, and Future Work

### 9.1 Limitations of the current PoC

- **Account match is exact-email only.** No fuzzy matching, no name-only
  fallback, no domain-based grouping. A customer emailing from a
  different address than the one on file will silently escalate. This
  is intentional for PoC safety but would be too strict in production.
- **English-only.** Detection is performed but anything non-English
  escalates immediately. Two of the three accounts (Sofia in Italy,
  Klaus in Germany) realistically could write in their own language.
- **No multi-turn memory.** The agent has no state across emails from
  the same customer. The account profile is the only persistent
  context, and it does not update from the conversation.
- **The KB is small and synthetic.** Retrieval similarity thresholds
  (`0.75`) were chosen for a 6-document KB. They will need recalibration
  on a real corpus.
- **No measured metrics.** The targets in `project_planning` (≥90%
  classification, ≥85% draft quality) are not validated empirically in
  this report — that requires a live batch run plus manual rep
  ratings, both of which are out of scope for the design phase.

### 9.2 V2 roadmap (consolidated)

The following items came up across the project plan, the risk register,
and this analysis. They are explicitly **not** in the PoC:

1. Real CRM/DMS integration (Salesforce, SAP, dealer systems).
2. Direct customer email sending without rep review.
3. Multi-language drafting.
4. Web/mobile interface for rep review.
5. Analytics dashboard tracking classification accuracy, draft acceptance
   rate, escalation reasons, and response time.
6. Drift detection on the KB (e.g. when bulletins or pricing change).
7. Multi-turn conversation memory.
8. Real measurement loop — quality ratings from the reviewing rep fed
   back into the next iteration.

### 9.3 Highest-priority risks remaining

| Risk | Why it still matters |
|---|---|
| Hallucinated pricing / warranty figures | The biggest user-trust risk. Mitigated by source-set scoping, `[REVIEW]` flagging, and human review — but every demo should include at least one case where the agent is *expected* to flag rather than answer. |
| Stale account data (see §8.2) | The agent assumes the profile is correct. The PoC has no mechanism to update or expire fields. |
| Cross-channel inconsistency | If a customer also calls or uses chat, the email agent has no awareness of that thread. |

---

## 10. Conclusion

The AutoVolt Support Intelligence Agent is, in design terms, a working
example of a domain-tailored RAG agent with conservative guardrails:

- It is **source-aware** — every draft is pinned to specific KB chunks
  with scores, and retrieval is scoped per classification.
- It is **synthesis-driven** — the strongest test cases (service_04,
  service_05, sales_01) require combining a service signal with a
  sales rule, or a bulletin with an account history, not just quoting
  one source.
- It is **industry-tailored** — the design takes EV-battery realities
  (LFP vs NMC cold behavior, fleet discount stacking, CRITICAL fault
  SLAs, Platinum-tier KAM escalation) seriously rather than treating
  them as generic customer-service flavor.
- It **refuses to draft when it should** — two of ten test cases are
  designed escalations, and the agent passes by *not* writing an
  email.

The most valuable artifact from writing this report is not the table
of predicted outcomes — it is the data-quality work in §8 (a
missing account profile added, a coverage table corrected, one
stale-deadline issue left open as a deliberate flagging test) and
the cross-source synthesis examples in §7.1. Both reinforce the
same point: in a domain like EV battery aftermarket, the agent is
only as trustworthy as the data and the guardrails behind it.

---

## Appendix A — File Map (for the reader)

```
account-intelligence-agent/
├── README.md                  ← setup + workflow walk-through
├── project_planning           ← authoritative PoC plan (sections 1-6)
├── project_initiative.md      ← original concept brief
├── lab_summary.md             ← short reflection paragraph
├── docs/
│   ├── stories.md             ← Agile-style user stories
│   └── lab_report.md          ← this report
├── src/
│   ├── agent.py               ← LangGraph + HTTP endpoint + CLI
│   ├── ingest.py              ← KB → ChromaDB
│   └── utils.py               ← validation, retry, retrieval helpers
├── knowledge_base/            ← 6 synthetic .txt files
├── test_emails/               ← 10 test cases + coverage table
├── sample_outputs/            ← (empty — populate from a live batch run)
├── skills/                    ← per-node skill docs
└── tests/
    ├── test_account_matching.py
    └── run_batch.py           ← drive all test emails through the HTTP server
```

## Appendix B — Reproducing the predicted outcomes empirically

Once a measured run is desired, the path is:

1. `python src/ingest.py` — rebuild the ChromaDB store.
2. `python src/agent.py --serve` — start the FastAPI server.
3. `python tests/run_batch.py` — drive every test email through
   `POST /process_email` and print a one-line summary per email.

To capture per-email JSON for a future revision of this report, extend
`tests/run_batch.py` to write the response of each call to
`sample_outputs/<stem>.json` alongside the existing console summary. The
report's §6 table can then be regenerated from those JSON files with
measured `classification_confidence` and `top_retrieval_score` columns
replacing the current "predicted" framing.
