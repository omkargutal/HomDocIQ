"""Stage B: mortgage details, copied exactly from the document."""
from backend.ai.llm import ask
from backend.validation.schema_validator import FieldsAnswer


def extract_fields(text: str) -> dict:
    instruction = ("Copy these mortgage details exactly as written in the document. Leave a field as an empty "
                   "string if it is not stated. Do not calculate or guess.")
    return ask(instruction, text, FieldsAnswer, 700).model_dump()
