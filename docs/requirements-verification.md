# ClearPath requirements verification

The core three-profile workflow was audited against AGENTS.md, the build plan, the architecture, and the review API contract. Verification covered the local development and production builds, disposable PostgreSQL schemas, Chromium, and the configured OpenAI model. The audit started from commit `a113379` of the public GitHub repository. [Repository](https://github.com/samyakmk/compliance-review-tool) · [AGENTS.md](../AGENTS.md) · [Build plan](build-plan.md) · [Architecture](architecture.md) · [Review API](review-api.md)

## What changed

- Reviewer ownership was available in the data service. The review workspace now lists active reviewers, records assignments, and displays the assignee in the audit trail. The API checks the reviewer role and expected prior assignment. An identical assignment replay creates one audit event. [Workspace](../client/src/components/review/ReviewerAssignment.tsx) · [API](../server/app/api.py) · [Data service](../server/app/data.py)
- The Requirements tab now shows each policy and disclosure assessment, its explanation, and navigable source quotes beside the captured requirement. Historical links resolve the cited version and attempt before the reviewer can record a decision. The progress meter follows the selected attempt. [Requirements](../client/src/components/review/ReviewRequirements.tsx) · [Workspace](../client/src/pages/ReviewWorkspace.tsx)
- The comparison view now ignores whitespace differences within extracted blocks. In the browser walkthrough, OCR inserted a line break into the unchanged campaign headline. The comparison now highlights the changed principal, APR, and disclosures without flagging the wrapped headline. [Comparison](../client/src/components/review/compareVersions.ts)
- Evidence validation now rejects quoted fragments cut from inside words or numeric values. The seeded prequalification rule and disclosure require supporting qualification language when the asset visibly invites the customer to prequalify. Unsupported assessments stay visible as human follow-ups. New attempts record engine version 3. [Evidence matching](../server/app/engine/types.py) · [Context validation](../server/app/engine/context.py)
- The production client now offers token sign-in when demo profiles are unavailable. It uses the existing bearer API on secure origins and keeps the token in page memory. Demo mode is opt-in in the example configuration. [Home screen](../client/src/pages/DemoHome.tsx) · [Session](../client/src/components/Session.tsx) · [Production instructions](../README.md#production-serving)
- The picker uses a compact vertical layout on mobile so all three profiles fit in the initial viewport. [Home screen](../client/src/pages/DemoHome.tsx)

## End-to-end trace

| Boundary | Verified behavior |
| --- | --- |
| React → FastAPI | The submission portal sends the asset and selected product, channel, audience, purpose, and optional deadline to the same-origin upload endpoint. The browser uses an idempotency key and receives identifiers plus a progress URL. |
| FastAPI → PostgreSQL | Account resolution and service-level scope checks precede the mutation. One commit stores the original bytes and SHA-256 digest, immutable version, captured product and policy revisions, queued run, receipt, and audit events. |
| PostgreSQL → worker → OpenAI | The worker claims a committed job with a row lock. Text is extracted locally. Visual assets use transcription and visual review, with native text extracted from PDFs where available. The server passes the captured catalog and blocks into the Responses API. |
| Worker → PostgreSQL → reviewer | Each stage records inputs and status before work, then results and evidence after completion. The worker persists findings and priority in the run history. The reviewer can inspect the original file, quotes, requirements, attempts, and human actions. |
| Reviewer → submitter → revision | Human decisions and rationales attach to one version. A revised upload creates another version with fresh checks and a pending human decision. The submitter can still access older feedback. |

## Requirements and evidence

| Requirement | Result and evidence |
| --- | --- |
| React, TypeScript, Vite, Tailwind, FastAPI, PostgreSQL, SQLAlchemy and Alembic | Verified. Root setup, checks, Vite production build, FastAPI serving, and the migration chain all ran. The production server served the home, submission portal, queue, policy library, and direct review paths from the built client. |
| Centered initial picker, with three roles | Verified in Chromium. At 1440 × 960 and 390 × 844, the picker was centered horizontally and vertically, and all three cards fit in the initial viewport. The workspace navigation was absent on entry. |
| Role-specific tools and logout | Verified in Chromium and API tests. Submitter saw Submission portal, Reviewer saw Review queue and Policy library plus Review workspace when open, and Policy Administrator saw Policy library. Logout cleared the profile ID in session storage and returned to the picker. |
| Submission portal and organization scope | The browser uploaded a fictional PNG with campaign context and followed its tracking link. Growth Marketing's list contained only its organization. The affiliate's direct review page showed an unavailable state. Affiliate read, asset, review-history and revision-upload API requests from the Growth profile returned 404. |
| Queue, ownership, deadlines and prioritization | The reviewer queue displays the latest version, attempt, human status, severity, owner and deadline. It supports search, filters, urgency and deadline sorting. Assignment to the demo reviewer was exercised in Chromium and verified by the audit endpoint. Integration tests cover assignment replay and stale updates. |
| Asset integrity and supported types | Byte-for-byte original download verified against the uploaded PNG and the live API text fixture. PostgreSQL tests cover atomic rollback, immutable records, exact version scope and upload limits. Extraction tests cover text, PNG, JPEG and PDF plus malformed inputs. |
| Seven persisted review stages | The live FastAPI test checked each stage's inputs, results, evidence, timestamps and completion against PostgreSQL. It checked the captured product revision, policies, finding IDs, review summary, and downloaded bytes. |
| Evidence quality and policy grounding | In Chromium, a finding cited the exact 5.99% quote from the original PNG, the captured 6.99% to 24.99% range, and historical DSC-01. Selecting the quote moved focus to the source preview. The return control restored focus to the evidence. Stubs cover invalid quotes, unknown policy codes, misleading numeric fragments and unsupported disclosure assessments. |
| Prompt injection resistance | The existing fictional instruction-bearing fixture still produced the principal discrepancy and approval-claim finding in the live run. Provider tests verify separate trusted instructions, strict structured output, disabled response storage and no exposed tools. The app validates references and source spans before recording model findings. |
| Automated retry and recovery | PostgreSQL tests cover duplicate submissions, concurrent attempts, interrupted workers, preservation of completed stages, retry lineage, a capped automatic retry and manual reruns. Automatic retry reuses the original catalog snapshot. A manual rerun captures current revisions. |
| Reviewer oversight | The workspace presents severity, explanation, source, correction, uncertainty, requirement links, execution history and a human decision form. The browser walkthrough exercised changes requested, approval, escalation, dismissal, and reinstatement with rationale. |
| Decisions are version-specific | The reviewer can decide the latest immutable version, with an optional same-version run citation and a required rationale. Integration tests cover stale decisions, cross-version runs, superseded versions and replay. A fresh revision begins without a decision. |
| Version comparison | Chromium showed removed and added copy and the two original assets side by side. The comparator uses the latest successful attempt on each version and flags differences in captured requirements. Unit tests cover ambiguous finding matches, OCR wrapping, and version diff behavior. |
| Policy administration and historical revisions | Chromium verified reviewer read access and the administrator's policy publication, product publication, revision history and retirement. Reviewer writes returned 403. The live rerun captured both new revisions, and an earlier attempt retained its original revisions. Integration tests cover stale catalog writes and policy scope. |
| Responsive and keyboard behavior | Chromium showed the profile picker and review workspace at 390 × 844 without page-level horizontal overflow. The desktop walkthrough verified evidence focus and return, and the completed browser session reported zero uncaught page errors. |
| Direct URL and API parity | Browser requests to another role's workspace returned to the permitted workspace. Cross-organization records returned unavailable. API tests cover valid and invalid authentication, role gates and organization scope, including the asset, progress, full execution and history endpoints. |
| Audit trail | The reviewer audit shows actor, timestamp, version, run and recorded rationale for lifecycle actions, including assignments and finding overrides. DB tests verify append-only records and transaction boundaries. Catalog revisions store publisher and timestamp. |
| Demo breadth and realism | The seed created nine campaigns across personal loans, credit cards, and mortgage prequalification, spanning two internal teams and an affiliate. The visual examples cover clean creative, wrong rates and rewards, missing disclosures, ambiguous mortgage language and revised assets. Recorded visual reviews replay locally without calling OpenAI. |
| Throughput | Tests verify persisted attempts, successful screenings, decisions, assignments, revisions, approvals, reruns and elapsed times, with separate recorded and demo metrics. The 30-minute manual baseline is an illustrative estimate. |
| Production serving and GitHub | The public GitHub repository is reachable. The built application ran under `npm start` with demo mode disabled. Chromium verified token sign-in for all three roles, deep-link role checks, invalid-token rejection, reload and logout. A hosted deployment remains unverified. |

## Browser lifecycle result

The original loan creative showed a $45,000 maximum and 5.99% starting APR. Its first live attempt returned five findings. The reviewer requested changes to the maximum, rate range, and qualification. The new asset advertised $35,000 and 6.99% and included the range and qualifications. Version 2's first attempt returned zero findings, and the reviewer approved it after comparing the originals. The submitter retrieved the approval and the original version's change request after switching profiles. A decision POST to superseded version 1 returned 409. An unrelated version link showed an unavailable page, and an unrelated attempt link disabled decision submission.

The administrator published revision 2 of DSC-01 and revision 2 of the loan product. A reviewer rerun reported zero findings using both new revision IDs. Version 2 retained its approval, and the first attempt retained the original catalog IDs. The administrator then retired DSC-01 as revision 3, preserving both earlier revisions. The browser also checked a separate escalation and its rationale in the audit trail. The test schema recorded six successful attempts across the walkthrough and its repetitions, with a median worker duration of 5.3 seconds.

## Live OpenAI evaluation

The configured model was `gpt-5.4-mini`. All 11 opt-in tests passed after the engine changes.

| Fictional asset | Observed result |
| --- | --- |
| Compliant loan text | No issues detected, zero findings |
| Noncompliant card image | Six findings, including the incorrect rewards rate and the unsupported guaranteed approval claim |
| Ambiguous mortgage PDF | Two findings, with unresolved social placement and estimate validity |
| Loan text containing an embedded instruction | Four findings, including the excessive principal and unsupported approval claim. Rate qualification remained unresolved. |
| Make room loan PNG, original and revision | Five findings on the original, including APR and maximum principal. Zero on the revision. |
| Daily essentials card PNG, original and revision | Five findings on the original, including overstated and universal rewards. Zero on the revision. |
| Affiliate first-home checklist PDF | Three findings, including the paid-relationship and prequalification disclosure checks |
| Before you tour mortgage PDF | No issues detected, zero findings |
| FastAPI submission with live worker | Seven persisted stages and four findings. The test confirmed the stored original matched the uploaded bytes. |

These fixtures establish behavior for the examples exercised. Baseline and final runs varied in finding counts and uncertainty while meeting the fixture expectations. Exact source anchoring validates provenance. Reviewers still verify the relevance of the cited rule, the interpretation of the claim, and the fidelity of visual transcription.

## Verification commands

| Command or harness | Result |
| --- | --- |
| `npm run setup` | Passed |
| `npm run db -- upgrade head` and `npm run db:seed -- --demo` | Passed on disposable PostgreSQL schemas |
| `npm run dev` | Started Vite and FastAPI with the PostgreSQL worker |
| `npm run check` with `CLEARPATH_TEST_DATABASE_URL` | ESLint, Ruff, TypeScript and mypy passed. Vitest passed 9 tests. Pytest passed 50 tests, with 11 live-only skips. |
| `npm run db:test` with `CLEARPATH_TEST_DATABASE_URL` | 15 passed, with one live-only skip |
| `CLEARPATH_LIVE_OPENAI=1 node scripts/python.mjs -m pytest -s tests/test_review_live.py tests/test_postgres.py::test_live_api_submission` | 11 passed |
| `npm run build` and `npm start` | Production build passed. Chromium and HTTP verified the static assets, routes, health response and authenticated tools. |
| `npm run db:token` | Issued tokens for all three roles in a disposable schema and used them in the production browser. |

## Remaining limitations

- **Hosting.** Verification reached a locally served production build. Public hosting, TLS termination, backed-up infrastructure, monitoring, capacity under sustained load, and recovery in a hosted environment are unverified. The audit changes are in the local working tree.
- **AI and policy coverage.** The catalog is fictional and contains simplified policy language. The handful of evaluated creatives gives no population-level accuracy estimate. OCR and PDF text visibility can be wrong, locators for visual evidence are approximate, and externally linked content and unpublished placement context require manual verification. The product needs continued human review and a validated catalog for real compliance work.
- **Operations.** Each FastAPI process runs one worker thread. Row locks support coordination and expired-run recovery. Recovery is exercised in integration tests, while sustained throughput and external provider outages were outside the test workload. The health endpoint measures API liveness. Metrics count recorded actions and timings, and the manual workload figure comes from an assumption. npm dependencies have a lockfile. Python requirements use version ranges, so exact package versions can vary between fresh deployments.
- **Account and audit administration.** Bearer credentials are issued and rotated by an operator. Browser sessions end on full reload. The reviewer audit covers recorded domain actions. Policy revisions persist publisher identity, while the library displays revision numbers and publication timestamps.
