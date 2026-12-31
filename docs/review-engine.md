# Automated review engine

ClearPath runs a seven-stage review of one immutable marketing asset version against the product revision and scoped policy revisions captured when the run was queued. The run provides evidence and corrections for the human reviewer. Approval, change requests, and escalation remain human decisions.

## Server interfaces

| Python interface | Behavior |
| --- | --- |
| `app.engine.worker.submit_for_review(factory, actor, product_id, campaign, upload, *, due_on=None, model=None)` | Create the submission, asset version, and first run in one transaction and claim it for synchronous execution. Execute after commit and return `SubmittedReview(submission_id, version_id, run_id, run_status)`. |
| `app.engine.worker.revise_for_review(factory, actor, submission_id, campaign, upload, *, model=None)` | Add a version and run its first review. The original version retains its review history. |
| `app.engine.worker.queue_submission(session, ...)` and `queue_revision(session, ...)` | Write an immutable version and queue its first run in the caller's transaction. FastAPI commits these with the idempotency receipt. |
| `app.reviews.queue_review(session, reviewer, version_id, engine_version=ENGINE_VERSION)` | Queue a reviewer-requested run for an existing version against the catalog current at queue time. |
| `app.engine.worker.process_next_review(factory, *, model=None)` | Recover an expired attempt and claim the next due run using PostgreSQL row locks. FastAPI calls this from its lifespan worker. |
| `app.engine.worker.execute_review(factory, run_id, *, model=None)` | Claim a specific queued run for trusted execution and return its terminal `RunStatus`. Duplicate claims raise `StateConflict`. |
| `app.reviews.read_review(session, reviewer, version_id, run_id)` | Return the captured product, policy snapshot on the run, steps, findings, and overrides for the selected version. |
| `app.engine.pipeline.review_asset(asset, catalog, scope, model, *, journal=None)` | Run the same pipeline without a database. Returns ordered findings and a summary. An execution error raises `ReviewError`. |

Use the [review API](review-api.md) for browser and other HTTP integrations. The synchronous Python interfaces remain available to trusted server callers.

Use the existing server settings for `OPENAI_API_KEY` and the optional `OPENAI_REVIEW_MODEL`. The default is `gpt-5.4-mini`. Choose a model supporting the Responses API, structured outputs, and image input. Run the migration before using the engine on an existing database. [OpenAI model capabilities](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

```sh
npm run db -- upgrade head
node scripts/python.mjs -m app.engine.worker <queued-run-id>
```

## Persisted stages

| Stage | Result and evidence |
| --- | --- |
| 1. Extract content | Validate the declared media type against the bytes. Record line locators for UTF-8 and native PDF text, visual transcript blocks with page and approximate region, and unreadable pages. |
| 2. Identify policies | Check the captured category, channel, and organization scope. Record rule candidates and source cues for known conditional requirements. |
| 3. Verify claims and terms | Compare explicit borrowing amounts, APRs, rate type, repayment options, named fees, rewards rates, and estimate validity with captured values and units. Record observed and approved values and contextual coverage still to be checked. |
| 4. Check disclosures | Record claim triggers and text that matches approved disclosures, ignoring case and punctuation around words. Paraphrases, omission, placement, and legibility require contextual verification. |
| 5. Review contextual and misleading claims | Assess all captured policies and disclosures. Evaluate ambiguity, visual prominence, missing or misleading qualifications, and claims outside the deterministic patterns. Record accepted assessments and counts of output with unusable references. |
| 6. Generate findings | Combine deterministic conflicts with evidence-backed model findings, deduplicate repeated findings, and persist them in priority order. |
| 7. Summarize | Record severity counts, ordered finding IDs, unresolved requirements, unreadable pages, and reviewer notes. |

Stage starts and completions have separate transactions. The worker holds no database transaction during Google downloads or model calls. Findings and Stage 6 commit together. The Stage 7 result, run summary, terminal status, and completion audit event commit together.

A finding stores `category`, `severity`, `title`, `reasoning` (the explanation), `correction`, `evidence`, and optional `uncertainty`. Its rule is identified by `policy_code` in the run snapshot, `product_refs` in the captured product revision, or both. Product references use `term:<key>`, `claim:<key>`, and `disclosure:<key>`. Each evidence item contains `quote` and `locator`, with a one-based `page` for visual assets and PDFs. A disclosure omission cites the triggering claim and explains the search for qualifying copy. Open the original asset through the existing version-scoped download endpoint to verify its presentation.

Run status `succeeded` means the engine completed. The summary assessment is `no_issues_detected`, `needs_human_review`, or `issues_found`. `unresolved_requirements` and `reviewer_notes` can accompany findings. Findings created before migration `0003_review_findings` can have null category and uncertainty and empty product references.

## Supported inputs and failure behavior

Use `text/plain` (UTF-8), `application/pdf`, `image/png`, or `image/jpeg`. The upload limit is 5 MiB. The engine accepts up to 12 PDF pages, 25 megapixels for a single-frame image, 500 extracted blocks, and 35,000 extracted characters across all sources. Plain text is decoded locally. Images and PDFs are sent inline to OpenAI for transcription and again for visual context. PDFs also supply a locally extracted text layer. Visual block locators are approximate and OCR quotes should be checked against the source. Plain text supports reading order. Placement that depends on missing layout, caption, or link destinations requires reviewer verification. [OpenAI file inputs](https://developers.openai.com/api/docs/guides/file-inputs)

For a submitted Google sharing link, the worker downloads the individual Drive file or a PDF export of a Doc, Sheet, Slide deck, or Drawing over HTTPS. The request starts without a Google login and requires permission to open and download the content anonymously. Download limits match the upload limits. A run records the digest and locators for the content it checked. A rerun fetches the current content. Restricted links, folders, Forms, and unsupported files require manual review. The [Google Drive download guide](https://developers.google.com/workspace/drive/api/guides/manage-downloads) describes Google's download and export permissions.

The OpenAI adapter uses `responses.parse` with strict schemas, trusted instructions separate from asset data, no callable tools, and `store=False`. URLs found within marketing content are treated as evidence. Credentials stay in server configuration. The server validates every proposed quote against the cited extracted block, rejects quotes cut from within words or numbers, and checks all referenced keys against the captured catalog. A rejected proposal or an invalid assessment leaves review work visible in the summary. The requirements view shows the contextual status and source evidence for each assessed policy and disclosure. The reviewer verifies semantic interpretation and visual transcription. [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

Unsupported formats are rejected at the HTTP boundary. Corrupt or encrypted inputs, unreadable assets, provider failures, refusals, and malformed structured responses produce a failed attempt and a reviewer-safe error. The active stage is marked failed and earlier completed stages stay available. The worker automatically retries eligible timeouts, transient provider errors, and expired attempts. See the [dispatch and recovery contract](review-api.md#dispatch-and-recovery).

## Verification

```sh
npm run check
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s tests/test_review_live.py
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s tests/test_postgres.py::test_live_api_submission
```

The default suite mocks the model. PostgreSQL integration tests require `CLEARPATH_TEST_DATABASE_URL` and use disposable schemas to test concurrent submission replay, worker claims, retries, and partial history. The opt-in pipeline evaluation sends fictional text, image, and PDF fixtures. The live FastAPI test submits a fictional loan ad, polls the actual background worker, downloads the uploaded asset, and compares the seven stage outputs and findings with the PostgreSQL records. Finding wording and counts can vary by model run.
