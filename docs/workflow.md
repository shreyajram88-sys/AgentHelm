# Workflow

The graph uses a real LangGraph `StateGraph` and explicit nodes: Supervisor Planning, Plan Validation, Task Dispatch, Specialist Execution, Reviewer Evaluation, Bounded Failure, and Supervisor Synthesis.

```mermaid
flowchart TD
  S([START]) --> P[Supervisor Planning]
  P --> V[Plan Validation]
  V -->|valid| D[Task Dispatch]
  V -->|invalid| F[Bounded Failure]
  D -->|ready task| X[Specialist Execution]
  D -->|all complete| Y[Supervisor Synthesis]
  D -->|unresolved/error| F
  X -->|success| R[Reviewer Evaluation]
  X -->|exception| F
  R -->|APPROVED| D
  R -->|REVISION_REQUIRED within limit| X
  R -->|FAILED or limit reached| F
  Y --> E([END])
  F --> E
```

Each model step uses one provider instance: plan generation, specialist outputs, review decisions, and synthesis. Safe metadata records provider, model, agent, duration, retry count, status, and optional provider-reported usage/request ID. Transient provider failures receive bounded exponential-jitter retries; authentication, model, malformed response, and token-limit failures do not. Errors/logs exclude prompts, credentials, and raw provider exception text. Task details expose assumptions and missing information. API callers may set execution_mode to mock or live; conflicts with server configuration return HTTP 409.

Dispatch chooses the first pending subtask whose dependencies are all complete, so Phase 1 is sequential while dependency structure is explicit. Review approval marks that subtask complete. Revision increments both task and workflow counters and re-enters the same specialist; the configured retry limit prevents loops. Agent and planning exceptions become state errors and take the failure path. Approved outputs are retained for downstream agents; the Supervisor prefers the Writing Agent's report as the final answer.


