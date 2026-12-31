# ClearPath demo quick start

Run `npm run dev` from the repo root and open [ClearPath](http://127.0.0.1:5173/). Use **Log out** to switch profiles. [First-time setup](../README.md#local-setup)

## Start with recorded reviews

Follow the local setup through migration and demo seeding. You can leave `OPENAI_API_KEY` empty for this walkthrough.

1. **Submitter.** Open **Make room for what's next** in **My submissions** and select version 1 to read the recorded change request.
2. **Reviewer.** Switch profiles and open the same submission from **Review queue**. On version 1, follow the APR finding to the quote on the original and open **Execution history** to see the saved stages. Use **Compare versions** to inspect the revision, then open version 2 and record an approval if it is pending. Check **Audit trail** for the version-specific decisions.
3. **Policy Administrator.** Find `DSC-01` in **Policy library** and open **Revision history**. Open **Daily essentials** as Reviewer to inspect a separate seeded approval.

## Run a live review

Live checks require `OPENAI_API_KEY` in the root `.env`.

1. **Submitter · Upload.** In **New submission**, name it **Demo – Make room**. Choose **ClearPath Flex Personal Loan** and **Email**. Use “Spring rate-check email” as the purpose. Attach [make-room-v1.png](../server/app/demo_assets/make-room-v1.png). Click **Submit for review**, then **Track this submission**.
2. **Reviewer · Request changes.** Open the campaign in **Review queue** after checks finish. Click the APR quote in **Findings**. Select **Request changes** and ask for a $35,000 maximum, 6.99% starting APR, and the full APR range and qualification beside the claim. Click **Record decision**.
3. **Submitter · Revise.** Open the campaign in **My submissions** and read the decision. Under **Upload a revision**, attach [make-room-v2.png](../server/app/demo_assets/make-room-v2.png) and click **Submit revised asset**.
4. **Reviewer · Approve.** After version 2 checks finish, use **Compare versions** to verify the fixes. Select **Approve**, enter a rationale, and click **Record decision**. Open **Audit trail** to show both decisions.
5. **Policy Administrator · Publish.** Search **Policy library** for `DSC-01`. Click **New policy revision** and add “Place the full APR range beside any numerical teaser” to **Requirement**. Click **Publish revision** and check **Revision history**.
6. **Reviewer · Verify.** On version 2, click **Rerun checks**. Once complete, open **Requirements** and use **Review attempt** to compare the policy revision across both attempts.
