"""Read bounded, explicitly supplied text content; no arbitrary file access."""

from typing import Any

from pydantic import BaseModel, Field

from tools.base import BaseTool


class DocumentReaderInput(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    filename: str = Field(default="document.txt", max_length=200)


class DocumentReaderOutput(BaseModel):
    filename: str
    character_count: int
    preview: str


class DocumentReaderTool(BaseTool[DocumentReaderInput, DocumentReaderOutput]):
    name = "document_reader"
    description = "Extract a short preview from text provided directly in the request."
    input_schema = DocumentReaderInput
    output_schema = DocumentReaderOutput
    authorized_agents = frozenset({"research", "analysis", "writing"})

    def execute(self, data: DocumentReaderInput) -> dict[str, Any]:
        return {
            "filename": data.filename,
            "character_count": len(data.content),
            "preview": data.content[:1000],
        }
