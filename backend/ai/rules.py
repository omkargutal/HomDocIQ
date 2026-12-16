"""Rule-based document type. The content decides; names and headings are never proof.

LE, CD and rules that look at the whole text give a firm answer. Rules that only
look at the top of page one are suggestions and go to a person (Needs Review).
"""
import re
from dataclasses import dataclass

# TRID forms: body wording only. Titles are deliberately NOT used, and both forms
# name each other, so the phrase "Loan Estimate" alone proves nothing.
LE = [r"save this loan estimate to compare", r"\bin 5 years\b", r"other considerations",
      r"by signing, you are only confirming that you have received this form",
      r"estimated closing costs includes", r"before closing, your interest rate", r"\bcomparisons\b.{0,80}use these measures"]
CD = [r"this form is a statement of final loan terms", r"closing information", r"disbursement date",
      r"summaries of transactions", r"calculating cash to close", r"loan calculations",
      r"borrower.paid", r"settlement agent"]

# (label, where to look, patterns, minimum hits). "head" = first 1200 characters.
RULES = [
 ("HUD-1 Settlement Statement", "all", [r"settlement statement", r"hud-?1\b", r"b\. type of loan", r"gross amount due from borrower", r"settlement charges"], 3),
 ("Good Faith Estimate (GFE)", "all", [r"good faith estimate", r"your adjusted origination charges", r"important dates", r"summary of your loan", r"these estimates are provided"], 3),
 ("Truth in Lending (TIL) Disclosure", "all", [r"truth.in.lending", r"annual percentage rate", r"finance charge", r"amount financed", r"total of payments"], 4),
 ("Uniform Loan Application (1003)", "all", [r"uniform residential loan application", r"type of mortgage and terms of loan", r"borrower information", r"monthly income", r"form 1003"], 2),
 ("Notice of Right to Cancel", "head", [r"notice of right to (cancel|rescind)", r"right to cancel"], 1),
 ("Promissory Note", "all", [r"borrower.s promise to pay", r"in return for a loan that i have received", r"\bnote holder\b"], 2),
 ("Mortgage / Deed of Trust", "all", [r"words used in multiple sections of this document", r"transfer of rights in the property", r"this security instrument", r"borrower covenants"], 2),
 ("Rider to Note/Mortgage", "head", [r"(adjustable rate|condominium|planned unit development|prepayment|balloon|1-4 family) rider"], 1),
 ("Assignment of Mortgage", "head", [r"assignment of (mortgage|deed of trust)", r"corporate assignment"], 1),
 ("Property Deed", "head", [r"(quitclaim|warranty|trustee.s) deed", r"grant(s)? to .{0,200}with quitclaim covenants"], 1),
 ("Loan Modification Agreement", "head", [r"(loan )?modification agreement", r"home affordable modification"], 1),
 ("Settlement / Release Agreement", "head", [r"settlement agreement", r"mutual release", r"release of all (claims|demands)"], 1),
 ("RFI / Notice of Error / QWR", "head", [r"qualified written request", r"notice of error", r"request for information", r"12 c\.?f\.?r\.? .{0,10}1024\.3[56]"], 1),
 ("Escrow Account Statement", "head", [r"escrow account (disclosure|statement|analysis|review)", r"escrow analysis"], 1),
 ("Payoff Statement", "head", [r"payoff (statement|quote|letter)", r"amount (needed|required) to pay off"], 1),
 ("Mortgage Billing Statement", "all", [r"(monthly |mortgage )(billing )?statement", r"amount due", r"payment due date", r"principal balance", r"loan number"], 4),
 ("Servicing Transfer Notice", "all", [r"servicing of your (mortgage )?loan", r"(transfer|assign)(red|ring)? .{0,40}servicing", r"new servicer"], 2),
 ("Default / Foreclosure Notice", "head", [r"notice of (default|intent to (accelerate|foreclose)|(mortgagee.s |trustee.s )?sale)", r"right to cure"], 1),
 ("Credit Report", "all", [r"credit report", r"equifax", r"experian", r"trans ?union", r"tradeline|date opened"], 3),
 ("Title Insurance Document", "head", [r"title insurance", r"commitment for title", r"(owner|loan) policy of title"], 1),
 ("Appraisal Report", "all", [r"uniform residential appraisal report", r"sales comparison approach"], 1),
 ("Tax Return / Tax Form", "head", [r"form 1040", r"u\.s\. individual income tax return", r"internal revenue service", r"wage and tax statement"], 1),
 ("SEC / Securitization Filing", "head", [r"securities and exchange commission", r"pooling and servicing agreement", r"prospectus supplement", r"mortgage pass.through certificates"], 1),
 ("Court Filing: Bankruptcy", "head", [r"bankruptcy court", r"proof of claim", r"chapter (7|11|13)"], 1),
 ("Court Filing: Order / Judgment / Opinion", "head", [r"court.{0,600}(\border\b|judgment|opinion|memorandum of decision)"], 1),
 ("Court Filing: Pleading / Motion", "head", [r"court.{0,600}(complaint|motion|answer|memorandum|petition|notice of appearance|opposition)"], 1),
 ("Affidavit / Declaration", "head", [r"affidavit of", r"declaration of"], 1),
 ("Audit / Expert Report", "head", [r"(forensic|mortgage|loan|securitization).{0,30}(audit|analysis)", r"expert (report|witness)", r"audit report"], 1),
 ("Service Agreement / Engagement", "head", [r"(agreement for|engagement) .{0,20}services?", r"engagement (letter|agreement)", r"retainer agreement"], 1),
 ("Invoice / Billing for Services", "head", [r"\binvoice\b", r"billing statement", r"payment receipt"], 1),
 ("Email (saved or printed)", "head", [r"(from|sent):.{0,200}(to|subject):", r"gmail - |\.com mail - "], 1),
 ("Letter / Fax", "head", [r"\bdear (mr|ms|mrs|attorney|sir|[a-z]+[,:])", r"via (facsimile|certified mail|e-?mail|first class)", r"facsimile (cover|transmittal)"], 1),
]

def hits(patterns, s):
    return sum(bool(re.search(p, s)) for p in patterns)

@dataclass
class Result:
    doc_type: str | None
    firm: bool
    reason: str


def _heading_conflict(raw: str, doc_type: str) -> str | None:
    other = {"Closing Disclosure (CD)": "loan estimate", "Loan Estimate (LE)": "closing disclosure"}[doc_type]
    first = [" ".join(l.lower().split()) for l in raw.splitlines() if l.strip()][:2]
    if any(l == other or l.startswith(other + " (") for l in first):
        return f"Heading says '{other.title()}' but the content is {doc_type}"
    return None


def classify(raw: str) -> Result:
    t = re.sub(r"\s+", " ", raw.lower())
    le, cd = hits(LE, t), hits(CD, t)
    for doc_type, mine, theirs, need in (("Closing Disclosure (CD)", cd, le, 4), ("Loan Estimate (LE)", le, cd, 3)):
        if mine >= need and mine > theirs:
            conflict = _heading_conflict(raw, doc_type)
            return Result(doc_type, not conflict, conflict or f"{mine} body markers")
    # whole-text rules first, so a heading never outranks the body
    for where, firm in (("all", True), ("head", False)):
        for label, rule_where, patterns, need in RULES:
            if rule_where != where:
                continue
            n = hits(patterns, t if where == "all" else t[:1200])
            if n >= need and (not firm or n >= 2):
                return Result(label, firm, f"{n} body markers" if firm else "Only top-of-page wording matched")
    return Result(None, False, "No rule matched")
