"""Shapes the AI answers must have."""
from typing import Literal

from pydantic import BaseModel

from backend.ai.rules import RULES

TYPES = ["Loan Estimate (LE)", "Closing Disclosure (CD)"] + [r[0] for r in RULES] + ["Other", "Unknown"]
FIELDS = ["borrower", "co_borrower", "loan_number", "property_address", "lender", "seller", "loan_amount",
          "interest_rate", "loan_term", "monthly_payment", "closing_costs", "cash_to_close",
          "document_date", "effective_date", "recording_information"]


class ClassificationAnswer(BaseModel):
    document_type: Literal[tuple(TYPES)]
    topic: str
    confidence: Literal["High", "Medium", "Low"]
    evidence: list[str]


class FieldsAnswer(BaseModel):
    borrower: str = ""
    co_borrower: str = ""
    loan_number: str = ""
    property_address: str = ""
    lender: str = ""
    seller: str = ""
    loan_amount: str = ""
    interest_rate: str = ""
    loan_term: str = ""
    monthly_payment: str = ""
    closing_costs: str = ""
    cash_to_close: str = ""
    document_date: str = ""
    effective_date: str = ""
    recording_information: str = ""


class SummaryAnswer(BaseModel):
    summary: str
