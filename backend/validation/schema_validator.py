"""Shapes the AI answers must have.

The type is open: the AI answers with a group (always one from the list) and a type (from the list, or a
new short name when nothing in the list fits). Use .label to get the one correct "Group (Type)" name.
"""
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from backend.ai import taxonomy

FIELDS = ["borrower", "co_borrower", "loan_number", "property_address", "lender", "seller", "loan_amount",
          "interest_rate", "loan_term", "monthly_payment", "closing_costs", "cash_to_close",
          "document_date", "effective_date", "recording_information"]

# The server is told the groups it may use (a JSON-schema enum); an answer with a slightly different
# spelling is matched to the nearest group instead of failing the whole document.
Group = Annotated[str, Field(default="", description="One of the group names in the list, or Unknown",
                             json_schema_extra={"enum": list(taxonomy.GROUP_CHOICES)})]
DocType = Annotated[str, Field(min_length=1, max_length=120,
                               description="A type from the list inside that group; if none fits, a new "
                                           "short name of 2 to 5 words without brackets")]


class _TypedAnswer(BaseModel):
    document_group: Group = ""
    document_type: DocType

    @field_validator("document_type", "document_group", mode="before")
    @classmethod
    def _text(cls, v):
        if v is None:
            return ""
        if not isinstance(v, str):
            raise ValueError("must be text")
        return " ".join(v.split())

    @field_validator("document_group")
    @classmethod
    def _group(cls, v):
        return taxonomy.match_group(v) or v if v else v

    @property
    def resolved(self) -> taxonomy.Resolved:
        return taxonomy.resolve(self.document_group, self.document_type)

    @property
    def label(self) -> str:
        return self.resolved.label


class ClassificationAnswer(_TypedAnswer):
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


class DetailsAnswer(BaseModel):
    """Mortgage details and summary in one answer, once the type is known (AI_CALLS=2)."""
    fields: FieldsAnswer
    summary: str


class FullAnswer(_TypedAnswer):
    """Type, details and summary in one answer (AI_CALLS=1): the server reads the text once.
    The order matters: the model decides the type before it writes the summary."""
    topic: str
    confidence: Literal["High", "Medium", "Low"]
    evidence: list[str]
    fields: FieldsAnswer
    summary: str
