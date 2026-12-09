# Upwork Portfolio Entry #1

## Project title

**Enterprise RAG Support Agent, Embeddable Chat Widget, and Evaluation Suite**

**Technology:** LangGraph + pgvector

## Live demo

https://run.app

## Skills and deliverables

- LangGraph
- RAG (Retrieval-Augmented Generation)
- Python
- FastAPI
- Supabase
- pgvector
- React
- TypeScript
- AI agent development
- Google Cloud Run

## Project description

### The business problem

Standard AI chatbots can:

- Generate hallucinated answers
- Leak information across departments
- Expose internal HR policies to external customers
- Frustrate users when they cannot hand off complex issues to human support

### The solution

I architected, tested, and deployed a multi-corpus Retrieval-Augmented Generation (RAG) support assistant backed by **LangGraph**, **Supabase pgvector**, and **FastAPI**.

The solution includes:

- A drop-in React and TypeScript chat widget
- An automated LLM-as-a-Judge evaluation suite

## Key engineering and safety highlights

- **Strict knowledge-base isolation:** Routes queries across separate corpora for Customer Support, HR Portal, and Internal IT, preventing external users from accessing internal policies.
- **Zero-hallucination two-gate refusal:** Blocks answer generation when retrieval confidence falls below the configured threshold and stops Server-Sent Events (SSE) streaming before any text is rendered if the model cannot cite verified source documents.
- **Seamless human escalation:** Detects requests for human support and posts structured escalation alerts directly to Slack instead of guessing at resolutions.
- **Drop-in embeddable widget:** Built a lightweight React and TypeScript widget under 105 KB gzipped using Shadow DOM, DOMPurify, and HMAC-signed session tokens. It is deployable on any client website with a single `<script>` tag and does not conflict with the host site's CSS.
- **Quantified accuracy:** Built a custom evaluation harness in `eval.py` that runs 140 automated trials across answerable, refusal, escalation, and adversarial prompt-injection tests.
  - 94% overall pass rate
  - 100% pass rate for refusal tests
  - 100% pass rate for escalation tests
  - 100% pass rate for adversarial security checks
  - Zero incorrect or hallucinated answers
- **Production Cloud deployment:** Containerized with Docker and deployed to Google Cloud Run with:
  - Automated CI/CD
  - Playwright browser tests
  - Pytest
  - Per-IP rate limiting
  - Digest-pinned, zero-downtime rollouts

## Modular extensions available for client deployments

- **Custom knowledge ingestion:** Supports automated ingestion pipelines for Markdown, PDFs, Notion, Confluence, and internal help centers.
- **Flexible model backends:** Configurable for OpenAI, Anthropic (Claude), Google Gemini, DeepSeek, or self-hosted Ollama.
- **Flexible escalation integrations:** Supports human handoff through Slack, Zendesk, Intercom, or HubSpot.
