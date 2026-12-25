"""The sample behind mock runs on the app screen: scripted replies, one invented paper, no key.

The first draft has a wrong number on purpose, so AgentHelm's real checks send it back.
"""

import re
from collections.abc import Sequence
from typing import Any

from evals.scripted import DOI, ScriptedModel
from llm.base import LLMResult

WRONG = "95%"
_ANALYSIS = f"""Comparison of the sample study's results ({DOI}):

- Errors fell by 41.5% with checks.
- Accuracy rose from 0.62 to 0.78.
- Review time increased by 12.4 minutes."""
_DRAFT = f"""# Do automatic checks make AI answers more reliable?

The sample study tested automatic checks on 1,250 answers from 14 systems ({DOI}).

## Key findings

- Errors fell by {{errors}} with checks ({DOI}).
- Accuracy rose from 0.62 to 0.78 ({DOI}).
- Review time increased by 12.4 minutes ({DOI}).

## Limits

The results may not hold for other languages ({DOI})."""


class SampleModel(ScriptedModel):
    """Keeps no position between calls, so a paused run can continue after a restart."""

    def generate(self, messages: Sequence[Any], *, agent_name: str, **options: Any) -> LLMResult:
        # The reviewer's note names the wrong number, so seeing it means the draft came back.
        prompt = " ".join(str(getattr(item, "content", item)) for item in messages)
        sent_back = re.search(rf"\b{WRONG[:-1]}\b", prompt)
        errors = "41.5%" if sent_back else WRONG
        replies = {
            "analysis": [{"content": _ANALYSIS}],
            "writing": [{"content": _DRAFT.format(errors=errors)}],
        }
        self.replies = {agent_name: replies.get(agent_name, [])}
        return super().generate(messages, agent_name=agent_name, **options)
