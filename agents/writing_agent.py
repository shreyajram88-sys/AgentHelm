"""Writing specialist assembles an organized report from prior outputs."""

from typing import Any

from agents.base_agent import AgentInput, BaseAgent


class WritingAgent(BaseAgent):
    name = "writing"
    description = "Produces a structured report while retaining provenance and caveats."
    system_instructions = "Preserve key findings, source references, and limitations."
    authorized_tools = ("document_reader", "text_analysis")

    def _execute(self, data: AgentInput) -> dict[str, Any]:
        sections = [
            f"## {output.agent_name.title()}\n{output.content}" for output in data.prior_outputs
        ]
        if data.revision_feedback:
            sections.append(f"## Reviewer revision\nAddressed: {data.revision_feedback}")
        report = "# Technical Summary\n\n" + "\n\n".join(sections)
        if self.settings.mock_mode:
            report += (
                "\n\n## Scope and limitations\n"
                "This offline demonstration uses deterministic mock findings. "
                "It does not represent live web research or externally verified evidence."
            )
        else:
            report += (
                "\n\n## Scope and limitations\n"
                "Use only the evidence and limitations in the supplied agent outputs."
            )
        return {
            "content": report,
            "structured_data": {
                "title": "Technical Summary",
                "sections": len(sections),
                "mock_mode": self.settings.mock_mode,
            },
            "sources": [source for output in data.prior_outputs for source in output.sources],
        }
