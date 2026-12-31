# Submission and review API

Apply `npm run db -- upgrade head`, seed the fictional catalog with `npm run db:seed`, and set `DATABASE_URL` and `OPENAI_API_KEY` in the server environment or ignored root `.env`. The API and worker start together in `npm run dev` and `npm start`. The interactive contract is at `/api/docs` and the OpenAPI schema is at `/api/openapi.json`.

Use an account-scoped `Authorization: Bearer <token>` header. Local operators issue tokens with `npm run db:token -- <email>`. PostgreSQL and OpenAI credentials stay server-side. With `CLEARPATH_DEMO_MODE=1`, the localhost demo UI gets the preset account list from `GET /api/auth/demo-profiles` and sends the selected ID in `X-ClearPath-Demo-Profile`. Demo requests use the same role and organization checks as bearer requests.

## Endpoints

| Method and path | Access and response |
| --- | --- |
| `GET /api/products` | Authenticated accounts get current product options with `id`, `code`, `category`, and `name`. Use `id` in the submission form. |
| `GET /api/policy-library` | Reviewers and policy administrators get the latest revision of every product and policy, including retired policies. |
| `GET /api/policy-library/products/{revision_id}` and `GET /api/policy-library/policies/{revision_id}` | Reviewers and policy administrators get the exact revision as `record` and a newest-first `history` of revision IDs, numbers, and publication timestamps for its code. |
| `POST /api/policy-library/products` | Policy administrators publish a product revision. Returns `201`. |
| `POST /api/policy-library/policies` | Policy administrators publish an active policy revision. Returns `201`. |
| `POST /api/policy-library/policies/{code}/retire` | Policy administrators publish an inactive revision of the current policy. Returns `201`. |
| `GET /api/submissions` | Reviewers get the queue with the latest version, attempt, finding severity, progress, decision, and ownership for each submission. |
| `GET /api/reviewers` | Reviewers get the IDs and display names of active reviewer accounts. |
| `PUT /api/submissions/{submission_id}/reviewer` | Reviewers assign an active reviewer and receive the current submission detail. |
| `GET /api/my/submissions` | Submitters get latest-version summaries for their own organization. Finding severity and count are withheld. |
| `GET /api/reviews/metrics` | Reviewers get all-time throughput for recorded workflow and seeded demonstrations, including the labeled manual-screening assumption. |
| `GET /api/submissions/{submission_id}` | Reviewers and the owning submitter organization get the latest version, campaign context, asset metadata, progress, and decision. Finding severity and count are withheld from submitters. |
| `GET /api/submissions/{submission_id}/versions` | Reviewers and the owning submitter organization get all version snapshots, newest first, with each version’s asset metadata, latest run and latest decision. Finding severity and count are withheld from submitters. |
| `GET /api/submissions/{submission_id}/audit` | Reviewers get all version-scoped audit events for a submission, oldest first, including actor, timestamp, action, version, run and details. Worker actions have a null actor. |
| `POST /api/versions/{version_id}/decisions` | Reviewer records an `approved`, `changes_requested`, or `escalated` outcome on the submission's latest version. Returns `201`. |
| `POST /api/versions/{version_id}/findings/{finding_id}/overrides` | Reviewer dismisses or reinstates a finding on its original run and version. Returns `201`. |
| `POST /api/versions/{version_id}/reviews/{run_id}/assessments` | Reviewer records a judgment on an item from the finished attempt. Returns `201`. |
| `POST /api/submissions` | Submitter uploads the first version and queues its first run. Returns `202`. |
| `POST /api/submissions/{submission_id}/versions` | Submitter in the owning organization uploads a new immutable version and queues its first run. Returns `202`. |
| `GET /api/versions/{version_id}/asset` | Owning submitter organization and reviewers can download the first uploaded file. Returns `404` for a link-only version. |
| `GET /api/versions/{version_id}/assets/{asset_id}` | The same accounts can download a specific file listed in the version's `files` array. |
| `GET /api/versions/{version_id}/reviews` | Owning submitter organization and reviewers get run states, newest attempt first. Error text is restricted to reviewers. |
| `GET /api/versions/{version_id}/reviews/{run_id}/progress` | Owning submitter organization and reviewers get the run state, `total_steps`, and ordered stage states. Stages appear when they start. Error text is restricted to reviewers. |
| `GET /api/versions/{version_id}/reviews/{run_id}` | Reviewers get the original run and evidence, review items and related checks, human assessments, and open approval checks. |
| `POST /api/versions/{version_id}/reviews` | Reviewer queues a fresh attempt against the current catalog. Takes no body. Returns `202`. |

## Throughput

The metrics response contains `recorded` and `demo` totals and the illustrative `manual_minutes_per_version` assumption. The two cohorts use the submission's seed origin, so subsequent activity on a seeded submission stays with that example. The `approvals` count follows the latest version and latest decision. Its `approvals_needing_review` subset uses the same recheck status as the queue. Subtract this subset to count approvals that are current. Distinct screened versions count a successful review once per version. Multiple reviews of a version still count as multiple attempts.

Timing fields are medians in seconds, or `null` when the sample is empty. Successful worker attempts use start-to-finish durations. The recorded cohort's decision timings use version submission to first decision and initial submission to the recorded approval. The demo cohort reports live-capture durations separately from worker timings. The worker runtime and illustrative baseline measure different things. Measuring time saved requires comparable human screening sessions.

## Policy library publication

- Product publication sends `code`, `category`, `name`, and the complete `terms`, `claims`, and `disclosures` maps keyed by reference. Each term has a `unit` and a `value` that can be text, an integer, a boolean, or a list of strings or integers. Each claim and disclosure has `text` and `condition`. A claim can include `status: "restricted"` to identify copy governed by the restriction in its condition. Claims without a status are approved subject to their conditions.
- Policy publication sends `code`, `title`, `kind` (`regulatory` or `internal`), `requirement`, and `source`. Optional `category`, `channel`, and `organization_kind` narrow applicability. The policy retirement body carries only `expected_revision`. Retirement copies the current requirement and scope into an inactive revision. Publishing a new active revision restores the code for future reviews.
- Every write requires `expected_revision`. Send `0` for a new code and the currently viewed revision number when editing or retiring. A newer publication results in `409`. Publication responses include the new revision's `id`, `revision`, and `created_at`. Codes identify a record across revisions and product categories are fixed.
- Catalog permissions apply to both bearer and demo profile authentication. Submitters retain access to the separate product options endpoint. Each newly queued attempt captures the current product revision and applicable active policies. Automatic retries retain the original snapshot.

## Upload and replay

Send submissions and revisions as `multipart/form-data`. Each version takes between one and ten assets total, including any mix of files and links. Version details return `files` in upload order and a `google_drive_links` array. The first uploaded file still populates the original top-level file metadata fields.

| Field | Contract |
| --- | --- |
| `file` | Repeat for each uploaded file. Each file must be nonempty and at most 5 MiB. Supported types are `text/plain` (UTF-8), `application/pdf`, `image/png`, and `image/jpeg`. |
| `google_drive_url` | Repeat for each HTTPS sharing link from Google Drive or a supported Google editor. Each link is limited to 2,048 characters. Reviewers open the links with their existing Google permissions. |
| `title` | Campaign title, up to 200 characters. |
| `channel` | `email`, `paid_social`, `landing_page`, `print`, or `other`. |
| `audience` | Optional string up to 200 characters. Defaults to an empty string. |
| `context` | Optional JSON object encoded as a text field, up to 16,384 characters. Defaults to `{}`. |
| `product_id` | UUID of the selected product. Required on initial submission. Revisions inherit the product. |
| `due_on` | Optional ISO date on initial submission. |
| `base_version_id` | Optional UUID on revision. Set to the version the submitter is revising. The server returns `409` if another version has since been added. The browser always supplies it. |

Both upload endpoints and the rerun endpoint require an `Idempotency-Key` header of 1 to 128 letters, digits, dots, underscores, or hyphens. Generate a fresh key for each intended mutation. Retry a lost or interrupted response with the same key and the same arguments, files and links. Concurrent requests with the same key and payload return the same submission, version, and run IDs. The receipt is scoped to the account and is committed with the mutation. Reuse with a different payload or endpoint returns `409`. A new key can create a separate submission with identical content.

The `202` body includes `submission_id`, `version_id`, `run_id`, `run_status`, and `progress_url`. The `Location` header matches `progress_url`. A fresh response reports `queued`. Replays report the original run's current status. Other responses include `401` for missing or invalid credentials, `403` for an unavailable role, `404` for an inaccessible or missing record, `409` for an open run or a reused key with different inputs, `413` for an oversized upload, `415` for an unsupported request or asset media type, and `422` for validation errors.

Automated checks use uploaded files, supported downloadable Google Drive links, and supporting text. Link-only versions use the same seven-stage review. The extraction result lists each link by submission order with its downloaded file metadata or a manual review reason. A run can review the remaining assets when a link is unavailable. When no submitted asset can be checked, the attempt records `drive_assets_unavailable`. Versions with Google Drive links or multiple uploaded files require a cleared overall assessment before approval.

## Human decisions and findings

- Send `reviewer_id` and `expected_reviewer_id` to set ownership. Use `null` as the expectation for an unassigned submission. The server rejects a stale assignment with `409`. A replay to the already assigned reviewer returns the current detail. Each assignment change records the actor, assignee, and latest asset version in the audit trail.
- A decision body includes `outcome`, a nonblank `reason` of at most 4,000 characters, and an optional same-version `run_id`. Include `expected_decision_id` with the current `decision_id` from the submission detail, or `null` for the first decision. A stale expected decision or superseded version returns `409`. The decision rationale appears in status and version history for the submitting organization. Use it to specify actionable changes when requesting a revision.
- Approval uses the latest terminal attempt and the current product and applicable policy revisions. Stale snapshots and running attempts return `409`. Send the execution's `review_state_id` as `expected_review_state_id` to bind approval to the assessments the reviewer saw. Submission summaries retain the recorded `outcome` and report `catalog_stale` and `approval_needs_review` for current triage.
- An assessment names a `target` returned in `items`, a `judgment` (`cleared`, `issue`, `uncertain`, or `use_automation`), a `reason`, and an `expected_assessment_id` or `null`. It can include corrected details, independently verified evidence, and a severity for findings. `manual:<uuid>` adds a missed check. Clearing the overall assessment requires verified evidence or a source location. It covers incomplete checks and required manual asset review. Address open reviewer assessments, confirmed regulatory issues, and blocking findings on their individual items. Subsequent adjustments require the reviewer to revisit the overall assessment as appropriate.
- Escalation can include `handoff_reviewer_id` and `expected_reviewer_id` to reassign the submission in the same transaction. Decisions can also include both `review_mode` (`assisted` or `manual`) and integer `handling_seconds` from 1 to 14,400.
- An override body includes `disposition` (`dismissed` or `reinstated`), a nonblank `reason` of at most 4,000 characters, and `expected_override_id` with the current override ID or `null` for the first override. Dismiss an active finding and reinstate a dismissed finding. A stale override ID or invalid disposition transition returns `409`.
- Dismissing a finding tied to a captured regulatory requirement returns `409`. Resolve the issue on the creative and rerun checks.
- Overrides and assessments require `Idempotency-Key`. Decision clients should supply it too. Earlier decision clients that omit the header receive a payload-scoped replay receipt. Receipt lookup precedes transition checks, so a successful retry returns the original record after a later change. Reusing a key for different input or another endpoint returns `409`.
- Reviewers can amend a decision on the latest version. Earlier decisions remain in the audit trail even after an amendment. Each revision starts with no decision and receives a separate review. Reruns create distinct attempts on the same version and its human decision continues to apply.

## Reading an execution

Poll the progress URL for `queued`, `running`, `succeeded`, or `failed`. Stage statuses are `running`, `succeeded`, or `failed`. Each stage reports its position and start and completion times. Reviewers also see any recorded error. The execution detail additionally returns `inputs`, structured `result`, and source `evidence`. Evidence is an array of quote and locator pairs, with a page when applicable. Empty arrays indicate a stage had no source quotes to report. An unfinished or failed stage may have a null result.

Positions 1–7 are extraction, policy selection, claims and terms, disclosures, misleading content, findings, and summary. A completed run includes its summary assessment and prioritized finding IDs. Findings link to the stage that recorded them and cite policy codes or product references in the captured revisions. A succeeded run has completed analysis. Approval requires a human decision. See the [automated review stages](review-engine.md#persisted-stages).

## Dispatch and recovery

- Upload storage, the immutable version, the first queued run, the audit entries, and the request receipt commit together. The worker polls every second when idle and uses `FOR UPDATE SKIP LOCKED` to claim a due run. PostgreSQL permits one open attempt per version.
- Each attempt captures an exact product revision and a snapshot of applicable policy revisions. A stage start commits before processing, and the stage's result and evidence commit afterward. Findings and stage 6 commit together. Stage 7, the run summary, and its terminal status commit together. No database transaction stays open during the OpenAI call.
- OpenAI connections and timeouts, HTTP 408, 409, 429 and 5xx responses, and attempts still running after six minutes qualify for one automatic retry. The worker marks the original attempt and any active stage failed, retains finished stages, and queues a new attempt with the same snapshot after a five-second delay. The new attempt starts at stage 1. Writes from an expired attempt are rejected after recovery.
- Check history when a run fails. An automatic retry appears as a separate run whose `retry_of_run_id` points to the original. Poll the replacement run's progress. After terminal failure, a reviewer can request a new run with a fresh key. Reviewer-requested reruns capture the catalog current at queue time.

To verify the API and persistence with OpenAI, set `CLEARPATH_TEST_DATABASE_URL` to a local PostgreSQL database where the test role can create schemas and use the configured server-side OpenAI key. The test submits a fictional asset and drops its disposable schema afterward.

```sh
CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s tests/test_postgres.py::test_live_api_submission
```
