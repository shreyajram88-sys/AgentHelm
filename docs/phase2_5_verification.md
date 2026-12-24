# Phase 2.5 Live Integration Verification

Verification date: 2026-11-13.

## Status summary

| Area | Status | Evidence |
| --- | --- | --- |
| Mock behavior | PARTIALLY VERIFIED | 32 offline-capable tests passed, including the Research and Analysis paths. Full pytest/mock demo startup fails while importing the installed `ormsgpack` binary because Windows Application Control blocks its DLL. |
| Live Groq smoke | VERIFIED | One structured request returned a valid response from provider `groq`, model `openai/gpt-oss-120b`, with usage and request metadata reported. No retry was allowed for the smoke request. |
| Individual agents with Groq | VERIFIED with Analysis correction | Supervisor planning and Research passed previously. After fixing the Analysis evidence handoff, Analysis and Writing passed one request each. Reviewer returned a valid `REVISION_REQUIRED` decision with metadata. |
| Groq end-to-end workflow | BLOCKED | LangGraph import remains blocked by the `ormsgpack` DLL policy denial; no full live graph run was attempted. |
| Crossref retrieval | VERIFIED | Public live Crossref request returned DOI-backed records; Research Agent integration preserved retrieved evidence and source URLs using a no-network stub LLM. |
| Full regression suite | PARTIALLY VERIFIED | 32 independent tests passed and 8 LangGraph workflow tests are blocked before collection. Ruff and compilation passed. |

## Analysis Agent diagnosis and correction

The live Research Agent stores Crossref results in `structured_data.retrieved_evidence`. Analysis previously read only `structured_data.findings`, which is used by mock research, so the live records were dropped and `evidence_available` became false. Analysis now converts each retrieved record's title, abstract, DOI, and URL into its downstream evidence context. `tests/test_analysis_agent.py` covers this mapping and verifies that Analysis only retains source URLs supplied by prior outputs.

The earlier SDK failure's exact HTTP status/provider error cannot be reconstructed. `LangChainCompatibleProvider` intentionally discards raw SDK exception text and the error metadata only retained the generic category `provider`; no structured logs or persisted exception details contained the missing status/code. After the evidence handoff correction, one controlled live Analysis request succeeded with the selected Groq model and usage metadata. This confirms the corrected path works but does not prove the old generic provider exception was caused by the missing evidence.

## Required live Groq environment

The owner-provided `.env` was validated without displaying its contents: live mode is enabled, the configured provider is Groq, the credential is non-placeholder, the selected model matches `openai/gpt-oss-120b`, and the base URL is the expected Groq endpoint. The `.env` file was not modified. One Groq structured smoke request succeeded. One additional live request each for Analysis, Writing, and Reviewer succeeded; Reviewer returned `REVISION_REQUIRED`. Supervisor planning and Research were not repeated.

## Research retrieval

The live retrieval adapter is independent of the LLM provider. It uses Crossref's public `/works` API, which exposes deposited scholarly metadata and may include abstracts; Crossref documents public access without registration and recommends a `mailto` parameter for its polite pool. No API key is required for public access. See [Crossref REST API documentation](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) and [access and authentication](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/).

A successful retrieval smoke test confirmed result records include titles and DOI URLs. A separate Research Agent integration smoke used those live records with a stub LLM, confirming evidence and source URL separation. The individual live Research Agent check also succeeded with Groq and Crossref. Crossref metadata is not full text, peer-review validation, or an independent fact check.

## Security and reliability

- `.env` is ignored by `.gitignore`; no key values were read or printed.
- Crossref's public adapter uses a bounded request timeout, caps results at ten, sanitizes transport/response errors, and never falls back to mock findings.
- Retrieved abstracts and metadata are framed as untrusted input. Final source URLs are constructed from returned DOI values and cannot be supplied by the LLM.
- Isolated provider checks verified timeout/authentication/rate-limit classification and a bounded retry on a simulated rate limit. Existing suite coverage also tests authentication error sanitization, but pytest could not run in this environment after the DLL policy block appeared.
- Groq timeout, authentication, and rate-limit behavior has not been tested against Groq. Local fake-provider classification/retry checks remain the only evidence for those paths.

## Offline regression and dependency investigation

The full test inventory contains 40 test functions. Running all tests through normal pytest collection fails before collection because `tests/conftest.py` imports the LangGraph graph and Windows Application Control blocks `ormsgpack`. With `--noconftest` and equivalent offline fixtures, all 32 independent tests passed across Analysis, agents, LLM provider behavior, configuration, Crossref parsing/failures, tools/security, task decomposition, and routing/retry. The 8 `tests/test_workflow.py` tests remain blocked. Ruff and `compileall` pass; `pip check` reports no broken requirements.

The project interpreter is Python 3.13.14, 64-bit. Installed versions are LangGraph 1.0.10, langgraph-checkpoint 4.3.1, langgraph-prebuilt 1.0.13, LangChain Core 1.7.7, and ormsgpack 1.13.1. Their metadata declares Python support covering 3.13; `langgraph-checkpoint` requires `ormsgpack>=1.12.0`, and the installed package satisfies it. The installed native extension is `ormsgpack/ormsgpack.cp313-win_amd64.pyd`, matching the interpreter ABI/architecture. `pip check` is clean. No compatibility mismatch is evident, and reinstalling/downgrading a compatible binary is not justified while Application Control explicitly blocks the DLL. The environment and security policy were left unchanged.

## Environment limitation

The current `.venv` import of `langgraph.checkpoint` fails with `ImportError: DLL load failed while importing ormsgpack: An Application Control policy has blocked this file.` This prevents full pytest collection, the LangGraph mock demo, and a full live workflow. No policy was bypassed or changed. Resolve the environment's DLL policy/dependency installation issue through the system administrator or approved software process, then rerun the workflow tests and one end-to-end live check.
