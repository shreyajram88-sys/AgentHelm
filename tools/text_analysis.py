"""Basic deterministic text statistics tool."""

import re
from typing import Any

from pydantic import BaseModel, Field

from tools.base import BaseTool


class TextAnalysisInput(BaseModel):
    text: str = Field(min_length=1, max_length=100_000)


class TextAnalysisOutput(BaseModel):
    word_count: int
    sentence_count: int
    character_count: int
    top_words: list[str]


class TextAnalysisTool(BaseTool[TextAnalysisInput, TextAnalysisOutput]):
    name = "text_analysis"
    description = "Summarize word, sentence, character counts and frequent words."
    input_schema = TextAnalysisInput
    output_schema = TextAnalysisOutput
    authorized_agents = frozenset({"analysis", "writing", "reviewer"})

    def execute(self, data: TextAnalysisInput) -> dict[str, Any]:
        words = re.findall(r"[A-Za-z0-9']+", data.text.lower())
        counts: dict[str, int] = {}
        for word in words:
            counts[word] = counts.get(word, 0) + 1
        return {
            "word_count": len(words),
            "sentence_count": len([s for s in re.split(r"[.!?]+", data.text) if s.strip()]),
            "character_count": len(data.text),
            "top_words": [
                w for w, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
            ],
        }
