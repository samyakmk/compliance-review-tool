# ClearPath

ClearPath is a pre-publication marketing compliance workspace for ClearPath Financial, a fictional consumer finance company offering personal loans, credit cards, and mortgage prequalification. Its internal marketing teams and affiliate partners submit creative for review. The existing Excel-and-email process leaves the compliance team doing routine checks by hand and tracking feedback, revisions, and approvals across files and threads. ClearPath is designed to help the team review more campaigns by doing those checks up front and keeping the entire review in one place.

**The compliance reviewer supervises the automated review and makes the final decision.** ClearPath combines rule-based checks for explicit product terms with AI analysis of copy and layout. It extracts the asset content, selects applicable requirements, verifies claims and terms, checks disclosures, assesses potentially misleading content, generates findings, and prioritizes them. ClearPath records the results of all seven steps and presents findings with source evidence, the applicable terms or policy revisions, and suggested corrections.

Reviewers start with a prioritized queue and a summary that surfaces unresolved checks and judgment calls. They can inspect the source and execution history, correct a finding, add their own assessment, or rerun checks. They approve, request changes, or escalate with a recorded rationale. Submitters can act on the feedback and upload a revision. Each version receives fresh checks and its own decision history. Policy administrators can update the catalog for future runs while reviewers retain access to the requirements used in earlier ones.

## Local setup

Use Node.js 20.19+, 22.13+, or 24+ in a supported release line, Python 3.12+, and a running PostgreSQL server. Run the commands from the repository root with a PostgreSQL role that can create databases. Use a dedicated local database for the fictional demo. If you already have a root `.env`, skip the copy command and edit it directly.

```sh
npm run setup
createdb -h 127.0.0.1 clearpath
cp .env.example .env
```

Set the following in `.env`.

```dotenv
DATABASE_URL=postgresql+psycopg://127.0.0.1/clearpath
CLEARPATH_DEMO_MODE=1
OPENAI_API_KEY=
```

Add your database role and password to `DATABASE_URL` if required by your PostgreSQL server. Leave `OPENAI_API_KEY` empty to explore the recorded reviews. Set a valid key for fresh checks, reruns, and AI draft generation. Those features send fictional asset or catalog content to OpenAI.

```sh
npm run db -- upgrade head
npm run db:seed -- --demo
npm run dev
```

Open [ClearPath](http://127.0.0.1:5173/). Choose a preset profile and use **Log out** in the sidebar to switch roles.

| Profile | What you can do |
| --- | --- |
| **Submitter** | Submit creative, track **My submissions**, read reviewer feedback, and upload revisions. |
| **Reviewer** | Prioritize and assign submissions in the **Review queue**, inspect evidence, and record decisions. |
| **Policy Administrator** | Manage approved terms, disclosures, and policy revisions in the **Policy library**. |

## Try the submission and review workflow

### Start with a recorded review

1. As **Submitter**, open **Make room for what's next** in **My submissions**. Select version 1 to read the change request.
2. Switch to **Reviewer** and open the same campaign in **Review queue**. On version 1, select the APR quote in **Findings** to locate it on the original creative. Open **Requirements** and **Execution history** to see the rules and checks behind it.
3. Use **Compare versions** to see what changed. Open the latest version, verify the corrections, then record an **Approve** decision with a rationale if it is pending. Open **Audit trail** to see the decisions for both versions.
4. Switch to **Policy Administrator**, search for `DSC-01` in **Policy library**, and open its **Revision history**.

See [other seeded campaigns](docs/demo-walkthrough.md#seeded-campaigns) for completed approvals, disclosure issues, and a case escalated for human judgment.

### Run a live review

With an OpenAI key configured, start a new campaign as **Submitter**. Choose **ClearPath Flex Personal Loan** and **Email**, add a campaign name and purpose, and upload [Make room v1](server/app/demo_assets/make-room-v1.png). Choose **Submit for review**, then **Track this submission**.

1. As **Reviewer**, open the campaign after the checks finish. Use the evidence to verify the advertised APR and loan amount, then select **Request changes**. Ask for the approved 6.99% starting APR, $35,000 maximum, and the full APR range and qualifying factors beside the rate claim. Choose **Record decision** to send the feedback.
2. As **Submitter**, read the feedback and use **Submit a revision** to upload [Make room v2](server/app/demo_assets/make-room-v2.png). The revision starts its own review.
3. As **Reviewer**, compare the two versions after the checks finish. Use **Review details** to resolve any open checks, then record a decision on the latest version.

**Marketing assets** accepts up to 10 files and Google Drive links per version. Upload PDF, PNG, JPEG, or UTF-8 text files up to 5 MiB each and paste one Google link per line. Automated checks can read supported Drive files, Docs, Sheets, Slides, and Drawings that anyone with the link can open and download. Restricted links, folders, and Forms require manual review. Use **Add supporting material** for context such as a caption or terms excerpt.

To restore the fictional data, log out and choose **Restore all data to default** on the profile picker. Confirming replaces all ClearPath data in the local demo database with the seeded examples.

## Checks

```sh
npm run check
npm run build
```

`npm run check` runs lint, type checks, and tests. Set `CLEARPATH_TEST_DATABASE_URL` to a PostgreSQL test database where your role can create schemas to include the integration tests. [Architecture](docs/architecture.md) · [Review engine](docs/review-engine.md)

## Production serving

After `npm run build`, stop the development server to free port 8000 and run `npm start`. Open the [built app](http://127.0.0.1:8000/). It uses bearer sign-in. Issue a token for an active account with `npm run db:token -- <email>` in a private terminal. Use `npm run dev` for the preset demo profiles.
