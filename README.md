# ClearPath

ClearPath is a compliance review workspace for financial marketing. Marketing teams submit creative and track revisions. Compliance reviewers inspect automated findings against the original asset, then approve, request changes, or escalate. Policy administrators maintain the approved product terms, disclosures, and rules used in future reviews. The local demo uses fictional loans, credit cards, and mortgage prequalification offers.

[Run the demo in six steps](docs/demo-quick-start.md)

## Architecture

The **React and TypeScript** client uses Vite and Tailwind CSS for the submission portal, review queue, review workspace, and policy library. In development, Vite proxies same-origin `/api` requests to **FastAPI**. After a build, FastAPI serves the client and API together.

FastAPI resolves the account, enforces role and organization access, and queues reviews for a background worker in the same process. **PostgreSQL** stores original asset bytes, immutable versions, captured catalog revisions, run history, and human decisions. SQLAlchemy handles persistence and Alembic manages migrations. The worker combines rule-based checks with structured **OpenAI** assessments. [Architecture](docs/architecture.md) · [API contracts](docs/review-api.md)

### Seven-step review pipeline

Each attempt captures the product and applicable policy revisions at queue time. The worker records each stage's inputs, results, status, and evidence in the run history.

| Step | What it does |
| --- | --- |
| 1. Extract content | Read text and transcribe visual assets, preserving source locations. |
| 2. Identify applicable requirements | Select policies and disclosures for the product, channel, and organization. |
| 3. Verify claims and product terms | Compare values such as amounts, APRs, fees, and rewards with approved terms. |
| 4. Check disclosures | Identify claims that trigger disclosures and check for qualifying language. |
| 5. Assess potentially misleading content | Review ambiguous claims, prominence, placement, and legibility in context. |
| 6. Generate findings | Combine and deduplicate findings with source quotes, requirement references, and suggested corrections. |
| 7. Prioritize and summarize | Order findings by severity and highlight unresolved items for the reviewer. |

The reviewer records a decision for the latest asset version after inspecting the evidence. [Review engine](docs/review-engine.md) · [Fictional compliance assumptions](docs/fictional-compliance.md)

## Local setup

Use Node.js 20.19+, 22.13+, or 24+ in a supported release line, Python 3.12+, and a running PostgreSQL server. Run the commands from the repository root. Set `PYTHON_BIN` before setup if you need a specific interpreter.

```sh
npm run setup
```

Create a local database owned by your migration role. For example, with a suitable PostgreSQL role and server on loopback, run `createdb -h 127.0.0.1 clearpath`. On a fresh checkout, copy the example configuration. If you already have a root `.env`, edit that file directly.

```sh
cp .env.example .env
```

Set `DATABASE_URL` to your local database, for example `postgresql+psycopg://127.0.0.1/clearpath`, and set `CLEARPATH_DEMO_MODE=1`. Leave `OPENAI_API_KEY` empty to browse recorded reviews locally. Set a valid key to run automated checks on new uploads and reruns. The server sends those fictional assets or their extracted content to OpenAI. The root `.env` is ignored by Git and read by the server. Process environment variables take precedence.

```sh
npm run db -- upgrade head
npm run db:seed -- --demo
npm run dev
```

Open [ClearPath](http://127.0.0.1:5173/). FastAPI runs on port 8000 with [API docs](http://127.0.0.1:8000/api/docs) and a [health endpoint](http://127.0.0.1:8000/api/health). The demo seed loads nine campaigns and includes recorded findings and version histories that can be opened without an OpenAI key. Repeat seeding publishes corrections to untouched reference records and refreshes untouched example reviews while preserving their history. See the [campaign audit](docs/fictional-compliance.md#seeded-campaign-audit).

## Preset profiles

Choose a profile on the local picker. Use **Log out** in the sidebar to return to the picker and switch roles.

| Profile | Opens | Use it to |
| --- | --- | --- |
| **Submitter** · Jamie Chen, Growth Marketing | **Submission portal** (`/submit`) | Upload creative, track **My submissions**, read decisions, and submit revisions for Growth Marketing. |
| **Reviewer** · Morgan Ellis | **Review queue** (`/queue`) | Search and prioritize submissions, open the review workspace, inspect evidence and history, and record decisions. The **Policy library** is available for reference. |
| **Policy Administrator** · Alex Rivera | **Policy library** (`/policies`) | Browse product terms and rules, publish catalog revisions, and retire policies. |

![ClearPath demo picker showing the three preset profiles](docs/screenshots/demo-profiles.png)

## Try the submission and review workflow

Use the fictional **Make room** loan creative. Following the upload and revision steps through fresh automated checks requires a configured OpenAI key.

1. **Submitter.** In **New submission**, enter a unique campaign name such as **Demo – Make room**. Select **ClearPath Flex Personal Loan** and **Email**, set the audience to “Existing customers,” and enter “Spring email linking to the rate-check page” as the purpose. Upload [Make room v1](server/app/demo_assets/make-room-v1.png), choose **Submit for review**, then open **Track this submission**.
2. **Reviewer.** Find the campaign in **Review queue** and open it after the checks complete. In **Findings**, select the APR evidence quote to locate it on the original. The ad shows 5.99% and $45,000. The approved starting APR and maximum are 6.99% and $35,000. Open **Requirements** for the captured product and policy revisions, and **Execution history** for the seven recorded stages.
3. **Reviewer.** In **Reviewer decision**, select **Request changes**, enter a rationale asking the submitter to correct the APR and principal and put the full APR range and qualifying factors alongside the rate, then choose **Record decision**.
4. **Submitter.** Open the campaign from **My submissions**, read the **Reviewer decision**, and attach [Make room v2](server/app/demo_assets/make-room-v2.png) under **Submit a revision**. Choose **Submit revision**. The revised asset starts its own automated review.
5. **Reviewer.** Open the latest version once its checks finish. Use **Compare versions** to inspect added and removed copy and the findings from both versions. Choose **Compare original assets** to inspect the files side by side. After verifying the corrections, select **Approve**, enter your rationale, and choose **Record decision**. Open **Audit trail** and check that the two decisions belong to their respective versions.
6. **Policy Administrator.** Search **Policy library** for `DSC-01` and open the policy. Use **New policy revision** to clarify where the full APR range and qualification should appear. Choose **Publish revision** and inspect **Revision history**. New runs capture the latest applicable revisions. An earlier attempt still points to the requirements it captured at queue time.

**Use recorded reviews offline.** In **My submissions**, open the seeded **Make room for what's next** and select version 1 to read its existing change request. In the reviewer workspace, select version 1 for its evidence and execution history. Then compare it with version 2, which has completed checks and awaits approval on a fresh seed. Use **Daily essentials** to inspect a seeded approval. You can test uploads, human decisions, and catalog edits locally. Fresh automated attempts report a failure if the OpenAI key is missing.

In **Marketing assets**, choose files, paste Google sharing links one per line, or do both. Each version accepts up to ten assets. Reviewers open the live Google Drive, Docs, Sheets, Slides, or Forms content using their Google permissions. To include a caption or terms excerpt, expand **Add supporting material**.

In **Review details**, inspect a finding or requirement alongside its evidence and record your own assessment when needed. [Reviewer walkthrough and timing guide](docs/demo-walkthrough.md)

![Reviewer workspace showing the original loan creative and its automated findings](docs/screenshots/review-evidence.png)

![Comparison of the original and revised loan creative](docs/screenshots/version-comparison.png)

![Policy Administrator viewing the APR disclosure rule and its revision history](docs/screenshots/policy-library.png)

[More fictional examples and the throughput metrics guide](docs/demo-walkthrough.md)

## Restore the local demo

On **Choose a demo profile**, select **Restore all data to default** and confirm **Restore data**. This clears the local ClearPath demo tables and reloads the fictional profiles, audited catalog, and sample campaigns. The restore runs in one transaction and works offline.

The saved baseline is the version-controlled [catalog and profile seed](server/app/seed.py), [campaign seed](server/app/demo.py), and [audited assets](server/app/demo_assets). It contains only fictional data. Use a dedicated local PostgreSQL database for demo mode.

## Checks

```sh
npm run check
npm run build
```

`npm run check` runs lint, type checks, and tests. Set `CLEARPATH_TEST_DATABASE_URL` to a PostgreSQL test database where your role can create schemas to include the integration tests. They create and drop disposable schemas. Use `npm run db:test` to run just those tests. Live OpenAI tests are opt-in. [Prompt 10 verification report](docs/requirements-verification.md)

## Production serving

After `npm run build` writes the client to `client/dist`, stop the development server to free port 8000 and run `npm start`. Open the [built app](http://127.0.0.1:8000/) to use the client, API, and background worker from the same server.

For deployment, inject the PostgreSQL URL and OpenAI key through the host's secret configuration, run the migrations, and serve the loopback app through an HTTPS reverse proxy. `npm start` uses bearer authentication even if `CLEARPATH_DEMO_MODE` is set. Use `npm run dev` for the local demo profiles. Issue an active account's token with `npm run db:token -- <email>` in a private operator session because the command prints the new credential. The browser keeps it in memory for the current page session.

The production command logs declared endpoint names, status codes, and incident IDs for unexpected request failures. API validation responses omit submitted values. Configure the hosting proxy and any telemetry collectors to omit raw URLs and query strings, credentials, request or response bodies, and exception locals. Keep SQL parameters and sensitive error details out of PostgreSQL logs. Verify these settings in the hosting environment before using sensitive data.

## Manual testing checklist

- [ ] Open each preset profile and verify its landing screen and sidebar tools. Log out between roles.
- [ ] Submit a fictional asset, open its tracking link, and verify that it appears in **My submissions** and the reviewer queue.
- [ ] Open a seeded version 1 finding, locate its quote on the asset, and check the captured requirements and seven execution stages.
- [ ] Read the version 1 change request, compare versions 1 and 2, then record or inspect the version 2 approval and audit trail.
- [ ] Publish a policy revision in the fictional database. Check its history and confirm that the reviewer can read the earlier captured revision.

[Build plan](docs/build-plan.md)
