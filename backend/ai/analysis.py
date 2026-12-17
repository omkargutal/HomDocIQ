"""Fewer AI calls per document: the server reads the text once per call, and with a 12,000-character
excerpt most of a call's time is spent reading it.

AI_CALLS in .env (used when the type, details and summary steps all use the same AI, the default flow):
  2  type on its own, then details and summary together (default)
  1  all three in one call: fastest, but on 94 real documents (17 Dec 2026) it chose a different type
     for 4 of them, once with confidence, while the type call on its own gave the same answer each time
  3  one call per step, as before
See analyse_with_ai in backend/workers/pipeline.py.
"""
from backend.ai.llm import ask
from backend.ai.classification import TYPE_TEXT
from backend.validation.schema_validator import DetailsAnswer, FullAnswer

FIELDS_TEXT = ("fields: copy these mortgage details exactly as written in the document. Leave a field as an "
               "empty string if it is not stated. Do not calculate or guess.\n")
SUMMARY_TEXT = ("summary: 80 to 120 words: the purpose of the document and its key details. State only what "
                "the document says.")


def analyse_details(text: str, doc_type: str, provider: str | None = None) -> DetailsAnswer:
    instruction = (f"This was identified as: {doc_type}. Answer both of these.\n" + FIELDS_TEXT + SUMMARY_TEXT)
    return ask(instruction, text, DetailsAnswer, 1600, provider=provider)


def analyse_document(text: str, provider: str | None = None) -> FullAnswer:
    instruction = (
        "Read the document and answer all of these.\n"
        + TYPE_TEXT +
        "topic: what the document is about, under 12 words.\n"
        "confidence: how sure you are of the type.\n"
        "evidence: up to 3 short phrases copied exactly from the document that show the type.\n"
        + FIELDS_TEXT + SUMMARY_TEXT)
    return ask(instruction, text, FullAnswer, 1600, provider=provider)
