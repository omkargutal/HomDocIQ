"""Uses the real local Qwen model on made-up text. Slow:  RUN_AI_TESTS=1 pytest tests/test_local_ai.py -s"""
import os

import pytest

from backend.workers.pipeline import analyse_with_ai
from tests.test_pipeline import CD

pytestmark = pytest.mark.skipif(not os.getenv("RUN_AI_TESTS"), reason="set RUN_AI_TESTS=1")

DETAILS = ("\nBorrower: Alex Example\nLender: Sample Bank\nLoan Amount $250,000\nInterest Rate 4.5%\n"
           "Loan Term 30 years\nProperty: 1 Test Street, Springfield\nClosing Date 03/04/2020")


@pytest.mark.parametrize("heading", ["Closing Disclosure", "Loan Estimate"])
def test_qwen_on_made_up_cd(heading):
    result = analyse_with_ai({"pages": [{"page": 1, "text": f"{heading}\n{CD}{DETAILS}"}], "metadata": {}})
    print(result)
    assert result["doc_type"] == "Loan documents (Closing Disclosure)"
    assert (result["status"] == "needs_review") == (heading == "Loan Estimate")
