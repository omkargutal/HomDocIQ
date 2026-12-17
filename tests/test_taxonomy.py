"""The classification list: its checks, its rules, and the names that reach the Excel report."""
import copy
import json

import pytest

from backend.ai import taxonomy
from backend.ai.rules import classify
from backend.validation import confidence as check
from backend.validation.schema_validator import ClassificationAnswer


def test_the_shipped_list_is_valid():
    assert taxonomy.validate(json.loads(taxonomy.FILE.read_text())) == []
    assert len(taxonomy.GROUPS) >= 15 and len(taxonomy.ENTRIES) >= 250


@pytest.mark.parametrize("entry", [e for e in taxonomy.ENTRIES if e.rule], ids=lambda e: e.label)
def test_each_rule_finds_its_own_sample(entry):
    result = classify(entry.rule["sample"])
    assert result.doc_type == entry.label, f"{entry.label} sample was named {result.doc_type}"


def test_every_label_fits_the_database_column():
    assert all(len(e.label) <= 80 for e in taxonomy.ENTRIES)


def _data():
    return copy.deepcopy(json.loads(taxonomy.FILE.read_text()))


def test_mistakes_in_the_list_are_found():
    d = _data(); d["types"][0]["group"] = "Made up group"
    assert any("not in 'groups'" in e for e in taxonomy.validate(d))
    d = _data(); d["types"].append({"group": "Land records", "type": "Promissory Note"})
    assert any("already used" in e for e in taxonomy.validate(d))
    d = _data(); d["types"].append({"group": "Loan documents", "type": "Bad (name)"})
    assert any("brackets" in e for e in taxonomy.validate(d))
    d = _data(); d["types"][0]["rule"]["patterns"].append("(unclosed")
    assert any("bad pattern" in e for e in taxonomy.validate(d))
    d = _data(); d["types"][0]["rule"]["min_hits"] = 99
    assert any("min_hits" in e for e in taxonomy.validate(d))
    d = _data(); d["groups"].remove("Other")
    assert any("'Other' is required" in e.replace("‘", "'") or "Other" in e for e in taxonomy.validate(d))
    assert taxonomy.validate([]) and taxonomy.validate({"groups": [], "types": []})


def test_load_stops_with_a_clear_message(tmp_path):
    bad = tmp_path / "t.json"
    bad.write_text("{not json")
    with pytest.raises(taxonomy.TaxonomyError, match="not valid JSON"):
        taxonomy.load(bad)
    with pytest.raises(taxonomy.TaxonomyError, match="not found"):
        taxonomy.load(tmp_path / "missing.json")


def test_names_come_out_as_group_and_type():
    r = taxonomy.resolve("Loan documents", "Promissory Note")
    assert r.label == "Loan documents (Note)" and r.known
    assert taxonomy.resolve("loan document", "note").label == "Loan documents (Note)"
    assert taxonomy.resolve("", "Closing Disclosure (CD)").label == "Loan documents (Closing Disclosure)"
    assert taxonomy.resolve("", "Loan documents (Note)").label == "Loan documents (Note)"
    assert taxonomy.resolve("Attorney correspondence", "Legal Services Letter").label == \
        "Attorney correspondence (Legal Services Letter)"
    assert taxonomy.resolve("Securitization documents", "service agreement").label == \
        "Securitization documents (Service Agreement)"
    assert taxonomy.resolve("Attorney correspondence", "Legal service").label == \
        "Attorney correspondence (Legal Services Letter)"


def test_listed_type_keeps_its_group_even_if_the_ai_names_another():
    r = taxonomy.resolve("Land records", "Note")
    assert r.label == "Loan documents (Note)" and r.known and "belongs to" in r.note


def test_new_type_is_kept_under_its_group_and_cleaned():
    r = taxonomy.resolve("Insurance documents", "wind (storm) damage claim form")
    assert not r.known and r.group == "Insurance documents"
    assert r.label == "Insurance documents (Wind Storm Damage Claim Form)" and "(" not in r.type
    long = taxonomy.resolve("Loan documents", "word " * 60)
    assert len(long.label) <= 80


def test_unknown_and_missing_types():
    assert taxonomy.resolve("Unknown", "").unknown
    assert taxonomy.resolve("", "Unknown").unknown
    assert taxonomy.resolve("Other", "").label == "Other (Unspecified)"
    assert taxonomy.resolve("Loan documents", "").label == "Loan documents (Other)"
    assert taxonomy.resolve("", "Something odd").group == "Other"


def test_report_name_for_old_and_empty_values():
    assert taxonomy.display_label("Closing Disclosure (CD)") == "Loan documents (Closing Disclosure)"
    assert taxonomy.display_label("Court Filing: Bankruptcy") == "Bankruptcy (Bankruptcy Court Filing)"
    assert taxonomy.display_label("Loan documents (Note)") == "Loan documents (Note)"
    assert taxonomy.display_label(None) == taxonomy.UNCLASSIFIED
    assert taxonomy.display_label("Unknown") == taxonomy.UNCLASSIFIED
    assert taxonomy.display_label("Invented Thing") == "Other (Invented Thing)"


def test_ai_answer_checks():
    ok = ClassificationAnswer.model_validate({"document_group": "loan documents", "document_type": "Note",
                                              "topic": "t", "confidence": "High", "evidence": []})
    assert ok.document_group == "Loan documents" and ok.label == "Loan documents (Note)"
    for bad in ({"document_type": "", "topic": "t", "confidence": "High", "evidence": []},
                {"document_type": "Note", "topic": "t", "confidence": "Sure", "evidence": []},
                {"document_type": 5, "topic": "t", "confidence": "High", "evidence": []},
                {"document_type": "Note", "topic": "t", "confidence": "High"}):
        with pytest.raises(Exception):
            ClassificationAnswer.model_validate(bad)
    new = ClassificationAnswer.model_validate({"document_group": "Insurance documents", "document_type": "Claim Form",
                                               "topic": "t", "confidence": "High", "evidence": []})
    assert new.label == "Insurance documents (Claim Form)"          # a new type is allowed
    schema = ClassificationAnswer.model_json_schema()["properties"]["document_group"]
    assert "Loan documents" in schema["enum"]


def test_decide_with_new_types():
    assert check.decide("Insurance documents (Claim Form)", "High", 2, None, False, "", ai_known=False)[2] is True
    assert check.decide("Loan documents (Note)", "High", 2, None, False, "")[2] is False
    assert check.decide("Loan documents (Note)", "High", 2, "Loan documents (Note)", True, "")[:2] == \
        ("Loan documents (Note)", "High")
    assert check.decide("Other (Unspecified)", "High", 2, None, False, "")[2] is True


def test_new_types_are_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(taxonomy, "NEW_TYPES_FILE", tmp_path / "n.jsonl")
    r = taxonomy.resolve("Insurance documents", "Claim Form")
    taxonomy.record_new_type(r, "a claim")
    taxonomy.record_new_type(r, "another")
    assert taxonomy.new_types() == [("Insurance documents", "Claim Form", 2)]


def test_every_prompt_group_is_listed():
    text = taxonomy.prompt_catalog()
    assert all(g in text for g in taxonomy.GROUPS)
