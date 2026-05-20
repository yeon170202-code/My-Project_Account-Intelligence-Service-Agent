# Lab Summary

This lab built a synthetic AutoVolt support agent that can process customer emails end to end with human review at the edge. The main architectural choice was to keep orchestration in `n8n` and keep reasoning in Python. That split makes the workflow easier to explain: n8n watches the inbox and moves messages around, while the Python agent does validation, classification, retrieval, drafting, and escalation formatting.

The hardest part was making sure every decision point stayed grounded in the retrieved knowledge base instead of drifting into generic LLM output. That is why the agent validates the sender against a known account profile, checks classification confidence, and checks retrieval relevance before drafting.
When any of those checks fails, the system escalates instead of guessing.

The workflow is structured as a LangGraph pipeline with the nodes `intake`, `classify`, `retrieve`, `draft`, and `finalize`. In practice, that means the agent first confirms the email is usable, then decides whether the request is service or sales, then pulls only the relevant documents, and finally drafts a rep-ready response. The final node converts the graph state into a compact JSON result that n8n can route on.

The knowledge base ingestion step was also important because it creates the local ChromaDB store that the agent queries later. Without that ingestion step, retrieval cannot work. I used synthetic documents for products, warranty, service bulletins, pricing, sales guidance, and account profiles so the RAG pipeline had enough realistic material to retrieve from during testing.

If I were to improve the lab further, I would add a visible n8n workflow export and a small test harness for the HTTP endpoint so the orchestration path can be demonstrated more quickly. I would also add more explicit logging around routing decisions so it is easier to audit why an email was drafted versus escalated.

Overall, the lab shows a practical pattern for email intelligence: let the automation tool handle integration and routing, let Python handle the model logic, and always keep a human review step before anything is sent to the customer.
