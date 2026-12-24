# AgentHelm Phase 2 Architecture

The code separates HTTP, orchestration, agents, tools, and shared schemas. The Supervisor owns planning and delegation. Research, Analysis, and Writing each have focused responsibilities; Reviewer provides a distinct quality gate. LangGraph coordinates execution over typed shared state.

```mermaid
flowchart LR
  Client --> API[FastAPI]
  API --> Runtime[Workflow Runtime]
  Runtime --> Graph[LangGraph StateGraph]
  Graph --> Supervisor[Supervisor]
  Supervisor --> Planner[Task Decomposer]
  Supervisor --> Research[Research Agent]
  Supervisor --> Analysis[Analysis Agent]
  Supervisor --> Writing[Writing Agent]
  Research --> Registry[Tool Registry]
  Analysis --> Registry
  Writing --> Registry
  Registry --> Tools[Calculator Â· Text Analysis Â· Document Reader Â· Research Mock]
  Research --> State[Typed Workflow State]
  Analysis --> State
  Writing --> State
  State --> Reviewer[Reviewer Agent]
  Reviewer --> Graph
  Graph --> Client
```

Agents receive the current subtask and completed upstream outputs. They do not call each other directly. The shared state carries the plan, task statuses, outputs, tool results, review feedback, retry counters, response, errors, and metadata. The registry checks each agent's authorization and validates tool payloads and results.

The shared `LLMProvider` protocol is used by planning, agents, review, and synthesis. Its factory returns a deterministic mock provider or provider-specific Groq/OpenAI adapters over the existing LangChain client. Adapters centralize structured output, bounded retries, usage/request ID extraction, safe errors, and metadata. Settings remain centralized in `app/config.py`; Gemini settings are reserved without a selectable adapter. Mock research emits synthetic examples. Live research uses a separate `ResearchProvider` adapter for Crossref metadata and abstracts, retaining DOI links independently of the LLM-generated explanation. Retrieval content is untrusted and failures do not trigger mock fallback. The graph accepts a checkpointer, but persistent storage is not configured.

