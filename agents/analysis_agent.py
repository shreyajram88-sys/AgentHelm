"""Analysis specialist consumes findings from dependency-complete tasks."""

from typing import Any

from agents.base_agent import AgentInput, BaseAgent
from agents.prompting import evidence_view, output_view
from orchestration.state import AgentOutput


class AnalysisAgent(BaseAgent):
    name = "analysis"
    description = "Compares evidence, alternatives, benefits, and tradeoffs."
    system_instructions = "Ground conclusions in supplied findings and state limitations."
    authorized_tools = ("calculator", "text_analysis")

    def _context_view(self, context: dict[str, Any], abstract_chars: int) -> dict[str, Any]:
        view = super()._context_view(context, abstract_chars)
        structured = view["structured_data"]
        if "provided_findings" in structured:
            # Plain-text findings are left out because they already appear in prior_outputs.
            findings = [
                {"topic": item["topic"], "findings": evidence_view(records, abstract_chars)}
                for item in structured["provided_findings"]
                if (records := [r for r in item["findings"] if isinstance(r, dict)])
            ]
            view["structured_data"] = {**structured, "provided_findings": findings}
        return view

    def _prior_view(
        self, outputs: list[AgentOutput], abstract_chars: int, text_chars: int
    ) -> list[dict[str, Any]]:
        # Research evidence is already in provided_findings.
        return [
            output_view(item, abstract_chars, text_chars, include_evidence=False)
            for item in outputs
        ]

    def _execute(self, data: AgentInput) -> dict[str, Any]:
        research = [item for item in data.prior_outputs if item.agent_name == "research"]
        items = []
        for output in research:
            structured = output.structured_data
            findings = structured.get("findings", [])
            retrieved_records = structured.get("retrieved_evidence", [])
            if not findings and isinstance(retrieved_records, list):
                findings = [
                    {
                        "title": record.get("title"),
                        "authors": record.get("authors"),
                        "published": record.get("published"),
                        "abstract": record.get("abstract"),
                        "doi": record.get("doi"),
                        "url": record.get("url"),
                    }
                    for record in retrieved_records
                    if isinstance(record, dict)
                ]
            items.append(
                {
                    "topic": structured.get("topic", output.task_id),
                    "findings": findings,
                }
            )
        if not items:
            items = [
                {
                    "topic": "Provided context",
                    "findings": [output.content for output in data.prior_outputs],
                }
            ]
        if not self.settings.mock_mode:
            return {
                "content": (
                    "Analyze only the supplied material. If the research context reports no live "
                    "findings, state that evidence is insufficient instead of adding outside facts."
                ),
                "structured_data": {
                    "provided_topics": [item["topic"] for item in items],
                    "provided_findings": items,
                    "evidence_available": any(item["findings"] for item in items),
                },
                "sources": [source for output in data.prior_outputs for source in output.sources],
            }
        text = "\n".join(f"{item['topic']}: {' '.join(item['findings'])}" for item in items)
        return {
            "content": "Comparison of reliability approaches:\n"
            + text
            + (
                "\n\nTradeoffs: retrieval depends on corpus and retrieval quality; "
                "evaluation depends on representative maintained cases; guardrails can "
                "reject malformed results but may add latency and miss ambiguous cases. "
                "Findings are illustrative mock outputs, not verified empirical comparisons."
            ),
            "structured_data": {
                "approaches": items,
                "limitations": ["Mock findings are not independently verified"],
            },
        }
