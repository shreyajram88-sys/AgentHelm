# Phase 2 Implementation Report

## Scope

Phase 2 adds provider-backed planning, specialist generation, review, and synthesis while retaining the Phase 1 graph, tools, and deterministic mock mode. It does not add memory services, deployment infrastructure, or a live web research integration.

## Provider design

`LLMProvider` is the common interface consumed by all model-using components. The factory selects the deterministic mock implementation or Groq/OpenAI adapters. Both network providers reuse the existing `langchain-openai` client dependency. Central settings validate live credentials and model selection; mock imports and tests need no credentials. Gemini values remain reserved and Gemini is not selectable.

Structured responses are validated with Pydantic schemas. Transient rate-limit, timeout, connection, and server errors receive bounded exponential-jitter retries. Authentication, invalid-model, token-limit, and malformed-response errors are classified without preserving raw provider text. Execution metadata records provider, model, component, timing, retry count, status, and usage/request identifiers only when supplied by the provider. The API exposes this metadata and rejects execution-mode mismatches.

The Research Agent uses a separate `ResearchProvider` interface and Crossref's public REST API in live mode. It preserves DOI/source URLs, title, authors, publisher, publication date, type, and deposited abstracts where available. Retrieved evidence is kept separate from the LLM-generated explanation. Retrieved content is untrusted input, and final source URLs come only from provider records. Retrieval errors are surfaced without fallback to mock data. Crossref needs no API key; optional `CROSSREF_MAILTO` identifies polite-pool queries.

User prompts and agent outputs are treated as untrusted input in model instructions. Structured logs use allowlisted metadata and exclude prompts and secrets.

## Configuration and use

Copy `.env.example` to `.env`, provide `GROQ_API_KEY`, set `GROQ_MODEL` to an exact owner-validated model, and set `AGENTHELM_MOCK_MODE=false`. `GROQ_BASE_URL` defaults to `https://api.groq.com/openai/v1`. OpenAI remains supported by selecting `LLM_PROVIDER=openai` and configuring its key/model. Never commit `.env`.

Run `python -m examples.run_groq_demo` for mock mode. To explicitly send live requests, run `python -m examples.run_groq_demo --live` after configuring Groq. The demo never displays credentials. The default API mode follows server configuration; a conflicting `execution_mode` is rejected with HTTP 409.

## Verification and limits

Mock mode and provider client construction are exercised without network requests. The test suite also checks schema parsing, retries/classification, metadata, API behavior, and safe logs. Live Groq calls require an owner credential and validated model. Live research status should only be claimed after a Crossref retrieval smoke test succeeds. Crossref supplies metadata and sometimes abstracts, not full text or quality assessment. Persistence remains process-local, and the workflow is synchronous.

See [architecture](architecture.md), [workflow](workflow.md), and [Phase 1 report](phase1_implementation.md) for additional details.
