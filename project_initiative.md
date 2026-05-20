# Combined Concept: Account Intelligence & Service Agent
The core idea:
One agent that serves both the sales rep and the service engineer on the same account — because the best upsell opportunity often comes right after a service interaction, and the best service experience comes when the engineer knows the account's sales history.

## 1. Two Entry Points, One Shared Brain
### Entry Point A — Sales (Option 1 logic):

Sales rep submits an account or opportunity via form
Agent retrieves account service history + sales playbook context
Returns: opportunity briefing + risk flags based on open service issues

### Entry Point B — Service (Option 4 logic):

Service engineer submits a service request
Agent retrieves product manuals + warranty policy + account's sales tier
Returns: resolution recommendation + upsell flag if account is eligible

The shared brain: One RAG knowledge base covering both domains — product docs, warranty policies, sales playbooks, account profiles.

## 2. How n8n and Python Split the Work
LayerToolRoleTriggern8nForm submission (sales or service entry point)Routingn8nDetects whether it's a sales or service request and routes accordinglyRAG + Agent logicPythonRetrieves context, runs LangGraph decision flow, generates outputOutput deliveryn8nSends structured briefing or resolution back via email or SlackEscalationn8nNotifies sales rep if service flags upsell opportunity, or escalates service case if unresolved

LangGraph Flow (Python side)
Input
  ↓
Classify request → Sales or Service?
  ↓                        ↓
Sales flow             Service flow
  ↓                        ↓
Retrieve account       Retrieve product
history + playbook     docs + warranty
  ↓                        ↓
Generate opportunity   Generate resolution
briefing + risk flags  recommendation
  ↓                        ↓
Flag open service      Flag upsell
issues as risks        opportunity
  ↓                        ↓
         Unified output
              ↓
         n8n delivers

## 3. Knowledge Base I need to Create (Synthetic)
This is the only thing standing between you and starting. You need 6–8 simple .txt files:
DocumentContentproduct_catalog.txt2–3 products with specs and common issueswarranty_policy.txtWarranty tiers, durations, eligibility rulesservice_bulletins.txtKnown faults and recommended fixessales_playbook.txtQualification criteria, objection handling, upsell triggersaccount_profiles.txt2–3 fictional accounts with sales tier and service historypricing_tiers.txtSales tiers and what service benefits each tier includes
All of these can be completely fictional but realistic — I can generate all of them for you when you're ready.

## 4. What Makes This Convincing to a Client

It solves a real organizational silo problem
It has two concrete user personas (sales rep, service engineer)
The upsell flag from service to sales is a tangible, measurable business outcome
n8n makes the automation layer visible and explainable without deep technical knowledge
The PoC is fully self-contained — no real CRM or ERP needed

