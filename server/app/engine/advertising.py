"""Scoped federal advertising requirements used in the fictional reference catalog."""

LOAN_ADVERTISING = "REG-Z24"
CARD_ADVERTISING = "REG-Z16"
MORTGAGE_ADVERTISING = "REG-N03"

LOAN_REQUIREMENT = (
    "Advertise only credit terms actually available. When stating a finance-charge rate, "
    "express it as an annual percentage rate (APR) and say if it can increase after "
    "consummation. A stated repayment period or number of payments, payment amount, "
    "finance-charge amount, or applicable down payment triggers clear and conspicuous "
    "disclosure of the repayment terms, APR, whether APR can increase after consummation, "
    "and any applicable down payment. A loan principal amount alone does not trigger those "
    "additional disclosures. Apply the electronic-ad provisions only when the submitted "
    "placement supports them."
)
CARD_REQUIREMENT = (
    "Advertise only credit terms actually available. An affirmative or negative reference "
    "to a covered account-opening term, including a periodic rate or no annual fee, "
    "triggers clear and conspicuous disclosure of any applicable finance charges of the "
    "types listed in 12 CFR 1026.16(b)(1)(i), periodic rates expressed as APRs and identified "
    "as variable where applicable, and any membership or participation fee that can apply. "
    "A rewards-only claim does not itself trigger these disclosures. If a promotional rate "
    "or fee is advertised, also check the applicable 12 CFR 1026.16(g) disclosures, including "
    "when it ends and the rate or fee afterward. Check any relied-on electronic table or "
    "link in context."
)
MORTGAGE_REQUIREMENT = (
    "For covered mortgage credit advertising, flag express or implied material "
    "misrepresentations about terms, including the consumer's ability or likelihood "
    "of obtaining credit and whether a product or rate is preapproved or guaranteed. "
    "Assess the impression of the whole creative, including language that presents "
    "a prequalification estimate as verified financing."
)


APR_RANGE_REQUIREMENT = (
    "For a numerical fixed personal loan APR or variable credit card purchase APR, "
    "use the approved terms and show the full applicable range and rate qualification "
    "beside the offer. Compare federal disclosure triggers against the separately "
    "captured Regulation Z rule."
)
LEGACY_APR_RANGE_REQUIREMENT = (
    "Express numerical annual borrowing rates as APR and match the current approved range and "
    "fixed or variable description. Include the applicable rate qualification beside the claim."
)
PREQUALIFICATION_REQUIREMENT = (
    "Describe prequalification as an estimate. Put the approved statement about "
    "approval, rate lock and underwriting near the invitation to prequalify."
)
LEGACY_PREQUALIFICATION_REQUIREMENT = (
    "Describe prequalification as an estimate. Include the approved statement about approval, "
    "rate lock and underwriting near the invitation to prequalify."
)
APPROVAL_REQUIREMENT = (
    "Flag guaranteed approval or unconditional eligibility whenever the approved product terms "
    "require credit approval, underwriting or other checks."
)
LOAN_TERMS_REQUIREMENT = (
    "Use the approved loan amount range and repayment options. "
    "Pair loan amount or qualification claims with the eligibility disclosure."
)
CARD_REWARDS_REQUIREMENT = (
    "Use the approved rewards rate on eligible purchases. Include exclusions and a link to "
    "the rewards terms. Flag universal rewards language such as 'with no exceptions'."
)
CREDIT_INQUIRY_REQUIREMENT = (
    "Limit soft inquiry claims to prequalification with the customer's permission. Flag "
    "claims that the full application cannot affect credit."
)
AFFILIATE_REQUIREMENT = (
    "Disclose the paid relationship with ClearPath before or beside the first call to action "
    "on every affiliate placement."
)

DISCLOSURE_CONDITIONS = {
    "rate-qualification": "Required beside any numerical APR claim.",
    "eligibility": "Required with amounts and application or qualification claims.",
    "purchase-apr": "Required beside any numerical purchase APR claim.",
    "rewards-qualification": "Required with rewards claims alongside a link to the rewards terms.",
    "prequalification": "Required when inviting customers to prequalify.",
    "estimate-validity": "Required when discussing how long an estimate remains valid.",
}
