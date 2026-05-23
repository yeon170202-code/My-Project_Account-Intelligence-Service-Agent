# docs/stories.md — Agile Planning

## Project: EV Battery After-Sales & Sales Intelligence Agent

---

## Agile Planning Overview

This document uses user stories for feature planning and adds a sprint view for
delivery tracking.

### Sprint Plan

| Sprint | Goal | Included Work | Estimate | Main Dependencies | Done When |
|---|---|---|---|---|---|
| Sprint 1 | Set up the project foundation | Epic 1: Knowledge base, environment, and test emails | ~3 hours | Git repo, Python environment, API keys, synthetic KB content | Core files exist, data is usable, and test emails cover the target scenarios |
| Sprint 2 | Build the intelligence layer | Epic 3: Ingestion, utilities, classification, retrieval, drafting | ~5 hours | Completed KB, ChromaDB, Anthropic API, LangGraph | Agent can classify, retrieve, draft, and escalate on low confidence |
| Sprint 3 | Connect the workflow | Epic 2 + Epic 4: Gmail API, n8n, webhook integration, end-to-end tests | ~5 hours | Working Python agent, n8n workflow, Gmail OAuth2 setup | Emails flow from trigger to agent to draft/escalation output |
| Sprint 4 | Finish documentation and demo assets | Epic 5: README, skills docs, report, demo prep | ~3 hours | Stable codebase, sample outputs, test runs | Documentation is complete and the demo can be shown without explanation gaps |

### Dependency Map

| Work Item | Depends On | Why It Matters |
|---|---|---|
| Knowledge base ingestion | Knowledge base documents | Retrieval cannot work until the documents exist and are embedded |
| Classification | Valid email input and Anthropic API | The agent must know whether the email is service or sales before routing |
| Retrieval | Classification result and ChromaDB index | Service and sales use different document sets |
| Drafting | Retrieved chunks plus account profile | The reply must be grounded in the right context |
| Escalation handling | Validation, classification, or retrieval failure | The agent must stop guessing when confidence is low |
| n8n routing | Structured JSON from the Python agent | n8n branches on the returned action field |
| Sample outputs | Working batch run | The outputs need to be produced before they can be documented or shown |
| Live demo | Stable webhook and Gmail trigger paths | The demo needs repeatable, visible results |

### Definition of Done

A story is done when all of the following are true:

| DoD Check | Description |
|---|---|
| Functional result exists | The requested feature works in the expected flow, not just in theory |
| Dependencies are satisfied | All prerequisite files, services, and setup steps are in place |
| Output is testable | The result can be verified with a test email, sample run, or screenshot |
| Failure handling is included | Errors or low-confidence cases escalate instead of guessing |
| Documentation is updated | Relevant docs, notes, or examples are added or refreshed |
| Output is reproducible | Another person can repeat the same action using the documented steps |

---

## Epic 1: Knowledge Base & Environment Setup

### Story 1.1
**As a** developer,
**I want** a working Python environment with all dependencies
installed,
**so that** I can build and test the agent without setup blockers.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Create GitHub repo and folder structure | 15 min | None | Repo exists, all folders created, .gitignore committed |
| Create and activate Python virtual environment | 10 min | None | venv running, pip available |
| Write requirements.txt and install dependencies | 20 min | venv active | All packages install without errors |
| Create .env file with API keys | 10 min | Anthropic account, Google Cloud Console | .env present locally, never committed, keys valid |

---

### Story 1.2
**As a** developer,
**I want** 6 synthetic knowledge base documents covering
EV battery products, warranty, service, and sales,
**so that** the RAG pipeline has accurate and realistic
content to retrieve from.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write ev_battery_catalog.txt | 20 min | None | 3 products documented with full specs |
| Write warranty_policy.txt | 15 min | None | Standard, extended, and premium tiers documented |
| Write service_bulletins.txt | 20 min | None | Minimum 5 bulletins with fault codes and resolutions |
| Write sales_playbook.txt | 20 min | None | Upsell triggers, objection handling, fleet pricing documented |
| Write account_profiles.txt | 20 min | None | 3 fictional accounts with full history |
| Write pricing_tiers.txt | 15 min | None | All pricing, discounts, and upgrade paths documented |

---

### Story 1.3
**As a** developer,
**I want** 10 realistic test emails covering service
and sales scenarios,
**so that** I can validate agent behavior end-to-end
during testing.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write 6 service test emails (fault, warranty, degradation, cold weather, critical fault, out-of-warranty) | 30 min | account_profiles.txt complete | Each email references a realistic account and scenario |
| Write 4 sales test emails (upgrade, extended warranty, pricing, competitor) | 20 min | account_profiles.txt, pricing_tiers.txt complete | Each email represents a realistic sales inquiry |

---

## Epic 2: Gmail API Integration

### Story 2.1
**As a** developer,
**I want** Gmail API configured and connected to n8n,
**so that** incoming customer emails automatically
trigger the agent workflow.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Create dedicated Gmail account for demo inbox | 10 min | Google account | Gmail account active and accessible |
| Set up Google Cloud project and enable Gmail API | 20 min | Google Cloud Console access | Gmail API enabled, OAuth2 credentials created |
| Configure OAuth2 credentials in n8n | 20 min | Google Cloud credentials, n8n running | n8n connects to Gmail inbox without auth errors |
| Configure n8n Gmail polling trigger (every 5 min) | 15 min | OAuth2 connected | n8n detects new test email within 5 minutes of arrival |
| Test email extraction (sender, subject, body) | 15 min | Polling trigger active | n8n correctly extracts and logs all email fields |

---

### Story 2.2
**As a** developer,
**I want** n8n to route drafted emails to the
correct rep via Gmail API,
**so that** service drafts go to service reps and
sales drafts go to sales reps automatically.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Configure n8n output routing (service vs sales vs escalation) | 20 min | Agent HTTP response working | Correct rep receives draft for each email type |
| Configure Gmail API send/forward for draft delivery | 20 min | OAuth2 connected | Draft email arrives in rep inbox within 2 minutes of agent response |
| Configure fallback notification if Gmail API fails | 15 min | Routing configured | Failed delivery logs error and triggers fallback alert |

---

## Epic 3: Core Agent Development

### Story 3.1
**As a** developer,
**I want** a working RAG ingestion pipeline,
**so that** all knowledge base documents are
embedded and retrievable via ChromaDB.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write src/ingest.py (load, chunk, embed, store) | 45 min | Knowledge base docs complete, Anthropic API key valid | All 6 documents ingested, ChromaDB populated without errors |
| Test retrieval with 5 sample queries | 20 min | ingest.py complete | Top retrieved chunks are relevant, similarity scores above 0.75 for in-scope queries |
| Tune chunk size and overlap based on retrieval test | 20 min | Retrieval tested | Retrieval quality confirmed across all 6 document types |

---

### Story 3.2
**As a** developer,
**I want** a utility module with shared helper
functions for validation, retry logic, and logging,
**so that** error handling is consistent across
the entire agent.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write input validation function (empty body, language detection, account matching) | 30 min | langdetect installed | Validation correctly flags empty, non-English, and unmatched emails in unit test |
| Write retry logic with exponential backoff for Anthropic API | 20 min | None | 3 retries with 2s/4s/8s delays confirmed in unit test with simulated failure |
| Write confidence threshold checker (0.75 cutoff) | 15 min | None | Returns correct True/False for above and below threshold scores |
| Write logging function (agent_runs.log, errors.log) | 20 min | None | Logs write correctly for successful run and error case |

---

### Story 3.3
**As a** developer,
**I want** a LangGraph agent that classifies incoming
emails and drafts professional responses using
retrieved context,
**so that** the agent handles service and sales
requests accurately and autonomously.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write LangGraph Node 1: parse and validate email input | 20 min | utils.py complete | Node correctly parses all 10 test emails and flags invalid inputs |
| Write LangGraph Node 2: classify request (service or sales) | 30 min | Anthropic API connected, retry logic in place | Correct classification on 9/10 test emails in isolation test |
| Write LangGraph Node 3a: service retrieval (bulletins + warranty + account) | 30 min | ingest.py complete | Retrieves relevant chunks for all 6 service test emails |
| Write LangGraph Node 3b: sales retrieval (catalog + pricing + playbook + account) | 30 min | ingest.py complete | Retrieves relevant chunks for all 4 sales test emails |
| Write LangGraph Node 4: confidence assessment | 20 min | utils.py confidence checker | Correctly triggers escalation path for out-of-scope inputs |
| Write LangGraph Node 5a: draft email (Anthropic API) | 45 min | System prompt engineered | Draft is professional, accurate, and uses only retrieved context |
| Write LangGraph Node 5b: escalation summary generator | 20 min | None | Escalation output includes original email, classification, retrieval summary, and reason |
| Write LangGraph Node 6: format and return output | 15 min | All nodes complete | Output is structured JSON with draft, classification, confidence score, and action taken |
| Engineer system prompt with role, tone, format, and 2 few-shot examples | 45 min | sample drafts available | Agent produces professional email drafts consistent with examples |
| Test each node independently | 30 min | All nodes written | Each node passes isolated test before full flow test |
| Test full agent flow with all 10 test emails via terminal | 30 min | All nodes tested | 90%+ classification accuracy, 85%+ draft quality, escalation triggers correctly |

---

## Epic 4: n8n Integration & End-to-End Testing

### Story 4.1
**As a** developer,
**I want** n8n connected to the Python agent
via webhook,
**so that** the full workflow runs end-to-end
from Gmail trigger to draft delivery without
manual intervention.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Expose Python agent as HTTP endpoint (webhook) | 20 min | agent.py complete | Agent receives POST request and returns structured JSON response |
| Connect n8n HTTP request node to Python agent endpoint | 20 min | Webhook active | n8n successfully calls agent and receives response for test email |
| Configure n8n error handling (agent failure → rep alert) | 20 min | Routing configured | Simulated agent failure triggers rep notification with original email |
| Run full end-to-end test with all 10 test emails | 45 min | Full n8n flow configured | All 10 emails processed correctly end-to-end, results documented |
| Simulate API failure and confirm error handling | 20 min | Error handling configured | Retry logic fires, fallback notification sent, error logged |
| Record end-to-end response time per email | 15 min | Full test complete | All emails processed in under 2 minutes |
| Save 3 best generated drafts to /sample_outputs | 15 min | Full test complete | 3 realistic, high-quality drafts committed to repo |
| Record fallback screencast of successful full run | 20 min | Full test passing | Video shows complete flow from inbox trigger to rep draft delivery |

---

## Epic 5: Documentation & Demo

### Story 5.1
**As a** developer,
**I want** complete agent-facing documentation
including AGENTS.md and skills/,
**so that** the agent specification and tool
descriptions are transparent and reproducible.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write AGENTS.md (role, tools, constraints, output format) | 30 min | agent.py complete | AGENTS.md covers all agent behaviors and is committed to repo root |
| Write skills/retrieval_skill.md | 20 min | ingest.py complete | Documents RAG tool: purpose, input, output, example |
| Write skills/classification_skill.md | 20 min | agent.py complete | Documents classification node: purpose, input, output, example |
| Write skills/drafting_skill.md | 20 min | agent.py complete | Documents drafting node: purpose, prompt structure, output format |

---

### Story 5.2
**As a** developer,
**I want** a complete README.md with setup
instructions and architecture diagram,
**so that** any reviewer can reproduce the
project from scratch.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write architecture diagram (Mermaid or image) | 30 min | Full flow tested | Diagram accurately reflects Gmail API → n8n → agent → rep flow |
| Write README.md (overview, setup, how to run, API details, file map) | 45 min | All code complete | Third party can set up and run project following README alone |
| Write lab_summary.md (reflection paragraph) | 15 min | Project complete | Covers hardest part, what to do differently, biggest open question |

---

### Story 5.3
**As a** developer,
**I want** a 5-7 minute demo video showing
the full autonomous workflow,
**so that** the project can be evaluated
without running the code locally.

**Tasks:**
| Task | Estimate | Dependency | Definition of Done |
|---|---|---|---|
| Write demo script (3 scenarios: service, sales, escalation) | 20 min | Full flow tested | Script covers all 3 scenarios with talking points |
| Record demo video | 30 min | Demo script ready, full flow passing | Video is 5-7 min, shows all 3 scenarios, explains architecture decisions |
| Link demo video in README.md | 5 min | Video recorded and uploaded | Link works and video is publicly accessible |

---

## Sprint Summary

| Epic | Estimated Total | Phase |
|---|---|---|
| Epic 1: Knowledge Base & Setup | ~3 hrs | Day 1 |
| Epic 2: Gmail API Integration | ~2 hrs | Day 1 |
| Epic 3: Core Agent Development | ~5 hrs | Day 2-3 |
| Epic 4: n8n Integration & Testing | ~3 hrs | Day 4 |
| Epic 5: Documentation & Demo | ~3 hrs | Day 5 |
| **Total** | **~16 hrs** | **5 days** |
