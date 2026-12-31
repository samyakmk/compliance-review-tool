# ClearPath demonstration

Use the three preset profiles on the local fictional database. Run `npm run db -- upgrade head`, then `npm run db:seed -- --demo`. Start `npm run dev`. Set `CLEARPATH_DEMO_MODE=1` in the root `.env`. Keep the configured `OPENAI_API_KEY` available for live submissions and reruns. The seeded queue and evidence open offline.

## Live walkthrough

1. **Submitter.** Upload [Make room v1](../server/app/demo_assets/make-room-v1.png) as **Demo – Make room**. Select **ClearPath Flex Personal Loan** and **Email**. Use “Existing customers” as the audience and “Spring email linking to the rate-check page” as the purpose. Open **Track this submission** to watch the automated checks.
2. **Reviewer.** Log out and select Reviewer. Search **Demo – Make room** in **Review queue**. Open the wrong-APR finding and follow its quote to the source asset. Compare the advertised 5.99% to the captured 6.99% minimum. Open **Requirements** and **Execution history** to show the policy revision and the seven persisted stages. Request changes with the $35,000 maximum, the 6.99% starting APR, and the full APR range and qualifying factors beside the claim.
3. **Submitter.** Reopen **Demo – Make room** from **My submissions**, read the decision, and use **Upload a revision** with [Make room v2](../server/app/demo_assets/make-room-v2.png). The revised image keeps the offer, corrects the numbers, and includes both disclosures.
4. **Reviewer.** Open the revised submission after its checks finish. Choose **Compare versions** and **Compare original assets**. Show the changed copy and resolved findings. Approve version 2 after verifying the corrected offer, then open **Audit trail**. Return to the queue and expand **Operational metrics** to see the recorded attempts, one revision, two decisions, and elapsed approval time.
5. **Reviewer.** Open **Northline Seller-ready guide**. Read the dismissed finding and the reviewer’s rationale. Check the paid partnership label before the CTA and the scope of the estimate disclosure. The phrase “proof you’re ready to buy” still needs human judgment about how a buyer might understand the estimate.
6. **Policy Administrator.** Find **DSC-01** in **Policy library**. Open **New policy revision**, clarify that the full APR range and qualification belong beside a numerical teaser, and select **Publish revision**. Show the revision history. Back as Reviewer, use **Rerun checks** on the loan to see the new revision in **Requirements**. Select the prior attempt to show the policy revision captured before publication.

Use **Log out** in the sidebar to switch profiles. For an offline presentation, start with the seeded **Make room for what's next**. Its original already has a change request and its clean revision awaits approval. Use **Daily essentials** to show a completed revision and approval history.

## Generate drafts in the demo

- **Submitter.** Choose a product and a **Demo scenario**, then select **Generate campaign**. Leave the product blank to draw from the current catalog. Choose **Vary the scenario** for a mix of qualified offers, conflicting claims, missing disclosures, and claims that need judgment. Edit the copy and choose plain text or PNG before submitting. On a submitted campaign, **Generate revised asset** uses the current product and available reviewer feedback to draft replacement copy.
- **Policy Administrator.** Use **Generate catalog draft** in a new product or policy form, or while editing a current revision. New drafts use fictional terms and sources. Revision drafts add guidance to the existing record.

In the local demo, these buttons call OpenAI using the server's configured `OPENAI_API_KEY`. Campaign drafting sends the relevant fictional catalog terms and requirements. Revision drafting also sends the original creative and reviewer feedback. The response fills an editable form. Submit or publish it when ready. Reviewers enter decisions, override rationales, and assignments themselves.

## Seeded campaigns

| Campaign | Source | What to show |
| --- | --- | --- |
| Make room for what's next | Growth Marketing email, [v1 PNG](../server/app/demo_assets/make-room-v1.png), [v2 PNG](../server/app/demo_assets/make-room-v2.png) | Wrong APR and loan maximum plus missing rate qualification. Version 1 has a change request. Version 2 clears the findings and awaits a decision. |
| Daily essentials | Growth Marketing paid social, [v1 PNG](../server/app/demo_assets/daily-essentials-v1.png), [v2 PNG](../server/app/demo_assets/daily-essentials-v2.png) | Inflated and universal rewards claim. The approved revision uses 2% on eligible purchases, shows exclusions and the terms URL, and keeps the accurate $0 annual fee. |
| Plan a project | Growth Marketing print, [PDF](../server/app/demo_assets/plan-a-project.pdf) | Clean flyer with the approved APR range and accurate no-origination-fee language. Ready for human review. |
| Northline First-home checklist | Northline Media sponsored landing page, [PDF](../server/app/demo_assets/first-home-checklist.pdf) | Change request for missing prequalification and paid partnership disclosures. |
| Northline Seller-ready guide | Northline Media sponsored landing page, [JPEG](../server/app/demo_assets/seller-ready.jpg) | Escalated interpretation of “proof you’re ready to buy,” with a recorded finding dismissal and rationale. |
| Before you tour | Lifecycle Marketing landing page, [PDF](../server/app/demo_assets/before-you-tour.pdf) | Approved example. The conditional 60-day estimate, permission for a soft inquiry, possible later hard inquiry, and no-rate-lock disclosure are accurately scoped. |

The PDF exports are image-only, so extraction reads the visible copy and disclosure layout. The seed also retains the original three text examples. The six visual campaigns replay live OpenAI evaluations against their original published fictional catalog revisions. Recordings cover the original seed catalog and the edition with explicit restricted-claim entries. The seed checks asset and catalog fingerprints, persists the outputs through the same seven stages, and preserves earlier records on repeat runs. Newly submitted assets and reviewer reruns use the current catalog.

## Reading the metrics

**Operational metrics** covers the database’s full history. A successful attempt is a completed automated run. A screened version is counted once even if it has several successful attempts. Reviewer actions count recorded decisions, overrides, assignments, and reviewer-initiated reruns. Approval counts use the latest version and its current decision.

Recorded workflow uses successful worker start and finish timestamps for median automation runtime. Time to first decision starts at each decided version’s upload. Time to approval starts at the original submission and ends at the current approval. The fictional demonstration history shows scripted lifecycle counts and separately reports elapsed times from the eight original live evaluations. Its replay timestamps serve audit ordering.

The illustrative baseline assumes **30 minutes of manual screening per successfully screened version**. Use it as a workload estimate. Measuring staff time or savings would require timing the manual workflow.

Re-run the opt-in provider evaluation with the configured server key.

```sh
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s tests/test_review_live.py -k demo_visual_asset
```
