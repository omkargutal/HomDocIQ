"""Stage C: a summary of about 100 words."""
from backend.ai.llm import ask
from backend.validation.schema_validator import SummaryAnswer


def summarise(text: str, doc_type: str, provider: str | None = None) -> str:
    instruction = (f"This was identified as: {doc_type}. Write a summary of 80 to 120 words: the purpose of the "
                   "document and its key details. State only what the document says.")
    for attempt in (instruction, instruction + " The summary must not be empty."):
        if summary := " ".join(ask(attempt, text, SummaryAnswer, 400, provider=provider).summary.split()):
            return summary
    return ""
