# ClearPath policy revision evaluation

The evaluation checks whether a change to a captured requirement changes the automated review of the same creative. Each case defines the expected requirement status and, where applicable, a finding with a real source quote. Clean controls check for unrelated findings and unnecessary reviewer follow-up. The existing live suite exercises ordinary loan, card, and mortgage reviews across text, image, and PDF uploads.

## Cases

| Change | Expected reviewer-visible result |
| --- | --- |
| Narrow the affiliate disclosure rule to a specific call to action | The generic creative has an affiliate finding under the original rule and is clean under the revised rule. |
| Move the mortgage disclosure trigger from a prequalification CTA to a soft-credit-check claim | A CTA-only asset has a cited finding under the original policy and disclosure. Both are not triggered under the revised catalog. |
| Require verbatim eligibility disclosure copy | Equivalent wording passes under the original condition, receives a cited finding under the revised condition, and passes once replaced with the exact copy. |
| Lower and then retire a scoped loan advertising cap through the policy API | The queued attempt keeps its original cap. A rerun cites the lower cap and the advertised amount. A post-retirement rerun omits the cap. Prior results, uploaded bytes, the product revision, and human decisions are checked across attempts. |
| Republish an identical affiliate requirement | The validation that sends an unsupported exemption for human review continues to apply. |
| Return conflicting or duplicate assessments and cite a retired policy | Conflicting and duplicate assessments stay unresolved. The retired reference is rejected. Independent product-term findings still reach the reviewer. |

## Baseline behavior

The evaluation used ClearPath engine code at `6be11ab` and the configured `gpt-5.4-mini` model. All 10 existing live controls passed. The 7 new direct pipeline variants ran twice each and met their full expectations in 5 of 14 executions.

| Live pipeline variant | Passed | Observed behavior |
| --- | ---: | --- |
| Original affiliate requirement | 0/2 | One run referred the rule for human review without a finding. The other produced a finding while labeling the requirement uncertain. |
| Narrower affiliate requirement | 1/2 | Both runs exempted the CTA. One still produced an unrelated marketing-claim finding. |
| Original mortgage trigger | 2/2 | The CTA produced a cited omission and issue assessments for both requirements. |
| Revised mortgage trigger | 0/2 | The same CTA produced a finding in one run and an unnecessary human referral in the other. |
| Equivalent eligibility copy under the original condition | 1/2 | One clean pass and one false positive. |
| Equivalent eligibility copy under the verbatim condition | 1/2 | One cited violation and one human referral without a finding. |
| Exact eligibility copy under the verbatim condition | 0/2 | Both runs recognized the copy as satisfying the requirement and still emitted a finding. |

The cap workflow ran twice through the policy API, queue, worker, and saved review endpoint. Both runs honored the queued $35,000 cap, cited the $35,000 claim against the revised $25,000 cap, and omitted the cap after retirement. Both also produced an unrelated APR finding on the original attempt, which kept the full workflow test at 0/2. The rerun verified that the original review and asset bytes were preserved and that the worker recorded no human decision.

The existing live FastAPI control persisted all seven stages and exposed the evidence-backed findings. The scripted checks rejected a retired policy reference and duplicate coverage while retaining the independent loan amount finding. They also reproduced two gaps. Republishing identical affiliate language disabled its deterministic fallback, and a policy could be marked satisfied alongside a retained finding for that policy.

## Safeguards implemented

1. The model uses the captured catalog for applicability, exceptions, and copy matching. Built-in cues run only when the captured requirement and its scope match a supported rule. An identical republication retains those cues, while a substantive edit receives contextual review. Numeric product comparisons still use the captured product terms. [Policy and term checks](../server/app/engine/checks.py)
2. The disclosure condition can end with the explicit sentence “Use the approved text verbatim.” The engine checks wording with case and punctuation preserved and whitespace normalized. A verified match in plain text can rule out a wording-only finding. The reviewer still receives any separate placement, visibility, or link finding. [Disclosure verification](../server/app/engine/checks.py)
3. The contextual review identifies which disclosure a finding directly concerns and whether it addresses wording, placement, or another obligation. A retained finding that conflicts with a satisfied or exempt assessment marks the requirement unverified with an explanation. [Contextual validation](../server/app/engine/context.py)
4. Readable plain text without rate language cannot trigger the recognized numerical APR house requirement. The safeguard defers to contextual assessment on visual assets, when rate language is present, or after a substantive change to the rule.

The evaluation includes a separate case where a revised mortgage condition does apply. For release evaluation, keep the original text, image, and PDF controls alongside unseen policy-edit pairs. Track cited findings, false positives, and human referrals separately.

## Verification after implementation

The engine version is `clearpath-review-v6`. `npm run check` passed with disposable PostgreSQL, including 89 Python tests and 11 frontend tests. The built app served its health endpoint and client routes on loopback.

Both live FastAPI tests passed. The cap workflow preserved the queued snapshot, found the violation under the tightened cap, and returned a clean assessment after retirement. The original review also returned a clean assessment, resolving the unrelated APR finding from the baseline. The ordinary upload control persisted all seven stages.

Six of eight live policy-change cases passed in the final run. The narrower affiliate rule, original and revised mortgage triggers, new mortgage applicability case, verbatim violation, and compliant verbatim copy met their expectations. The original affiliate case referred the requirement for human review without a cited finding, and the model still flagged an allowed eligibility paraphrase.

Eight of eleven live core controls passed. Two card creatives lacked the expected cited regulatory finding. The approved card creative generated a link verification finding, although the control expected a clean result. The current core suite includes updated card expectations and an additional card control, so the counts use different fixtures from the original baseline.

## Reviewer supervision update

Engine v7 adds source-linked claim checks and validates recognizable affiliate omissions, card fee and rewards language, and plain-text eligibility wording against the captured catalog. The last combined live run passed 18 of 19 cases. All 11 core controls passed, including the card findings and the corrected card creative. The remaining case had the correct coverage and zero findings, but a discarded proposal still triggered a human referral.

After separating discarded proposals from open requirements, the targeted live policy suite passed seven of eight cases, including all three verbatim controls. The revised mortgage disclosure correctly showed as exempt in the remaining case. The overall result still requested human review because other applicable policy assessments were unverified. Reviewers can inspect and resolve those assessments individually with recorded evidence.

## Reproduce

```sh
npm run check
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s \
  tests/test_policy_review_live.py tests/test_review_live.py
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s \
  tests/test_postgres.py::test_live_policy_revision_changes_review_of_the_same_asset
```

Set `CLEARPATH_TEST_DATABASE_URL` to a disposable PostgreSQL database before running database-backed tests. The live suite uses the configured OpenAI model and fictional data. Its assertions cover policy statuses, references, verified quotes, and clean controls. The two previously expected failures now run as regular regressions.
