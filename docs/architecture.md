# ClearPath architecture

## Application and data layer

React and TypeScript render a demo profile picker and four work screens. The submission portal, review queue, review workspace, and policy library read persisted PostgreSQL records. Vite proxies relative `/api` requests to FastAPI in development. After the build, FastAPI serves the client and API on one origin, including direct entry to each screen. `GET /api/health` checks that the API process is responding.

FastAPI accepts authenticated uploads, queues automated reviews, and exposes version-scoped progress and execution history. The API and review worker run in the same FastAPI process in development and production. In local demo mode, the standalone profile picker opens role-specific tools. Reviewers can inspect the original asset, findings, captured requirements, and seven-stage execution history together. Findings link to the exact product and policy revisions in the read-only library. Policy administrators use the same library to publish new revisions and retire policies. Submitters can find their organization’s submissions in the portal, track progress, read feedback on each version, and upload revised assets. FastAPI resolves the selected account and applies the same service-level authorization as for bearer callers. See the [review API contracts](review-api.md).

| Directory | Responsibility |
| --- | --- |
| `client/src/pages/` | Demo profile picker (`/`), submission portal (`/submit`), review queue (`/queue`), review workspace (`/reviews` and `/reviews/:submissionId`), and policy library (`/policies`) |
| `client/src/components/` | Shared presentation components |
| `client/src/api.ts`, `useResource.ts` | Typed same-origin API calls, refresh, and polling |
| `client/src/styles.css`, `client/tailwind.config.js` | Shared typography, color tokens, panels, controls, and focus states |
| `server/app/models.py` | SQLAlchemy models, enums, and typed catalog and evidence values |
| `server/app/catalog.py`, `data.py`, `reviews.py` | Catalog publication, submission and asset access, review execution, and human actions |
| `server/app/engine/` | Seven-stage automated review and OpenAI integration |
| `server/app/auth.py`, `api.py`, `api_types.py` | Account resolution, role checks, uploads, progress, and execution contracts |
| `server/app/review_requests.py` | Account-scoped idempotency receipts for uploads, reruns, decisions, and overrides |
| `server/app/seed.py`, `demo.py` | Fictional catalog and accounts, opt-in persisted review examples, and operator token issuance |
| `server/app/metrics.py` | Reviewer-only throughput API for recorded workflow and fictional demonstration history |
| `server/migrations/` | Alembic configuration and revisions |
| `server/tests/` | API, configuration, and isolated PostgreSQL integration tests |
| `scripts/` | npm entry point for the repository-local Python environment |

## Domain terms

| Term | Meaning |
| --- | --- |
| Product | Personal loan, credit card, or mortgage prequalification offering with approved terms |
| Marketing asset | Content submitted by an internal marketing team or affiliate partner |
| Submission | Review request with campaign, product, channel, submitter, ownership, and deadline |
| Asset version | Immutable asset content and campaign context captured for a submission or revision |
| Product revision | Published set of approved terms, approved and restricted claims, and required disclosures |
| Policy revision | Published internal or regulatory rule with category, channel, and organization scope |
| Review run | One execution of automated checks for a specific asset version |
| Review step | One check with recorded inputs, results, status, and evidence |
| Finding | Category, severity, explanation, captured policy or product references, asset evidence, suggested correction, and uncertainty when applicable |
| Decision | Human approval, request for changes, or escalation for an asset version |

## Review lifecycle

1. The submission portal captures the asset and campaign context and creates an immutable asset version. The queue shows ownership, deadlines, and the status of the latest version.
2. An automated run extracts content, identifies applicable policies, verifies claims and product terms, checks disclosures, flags potentially misleading content, generates findings, and prioritizes issues in a summary. Persist the policy versions and each step’s inputs, results, status, and evidence. Record failures so a reviewer can see what completed and request a rerun.
3. The review workspace pairs the asset with evidence, suggested corrections, and execution history. Review details connect the overall assessment to findings, policies, disclosures, checked claims, and extracted source text. Reviewers can append a judgment, rationale, corrected details, and verified evidence to each item. Findings also support severity corrections, dismissal, and reinstatement. The original run remains immutable. Reviewers can approve, draft editable feedback from findings, or escalate with an optional handoff to another reviewer.
4. Submitters read feedback and upload revised creative from the status link. The new immutable version carries forward the campaign context in the browser flow and queues fresh checks in the upload transaction. It starts without a human decision. Earlier versions keep their assets, decisions, runs, and overrides.
5. Reviewers inspect any version or compare two earlier-to-later versions. The comparator shows asset and campaign changes, added and removed extracted copy, and the original assets side by side on request. Finding comparison uses the latest successful attempt on each version. It pairs findings one-to-one using category, requirement references, normalized titles and evidence, and leaves ambiguous candidates unmatched. It retains automation's original findings and shows dismissals as separate reviewer annotations. The UI flags differing engine or catalog revisions and incomplete extraction. The reviewer audit trail includes actor, timestamp, version, action and any recorded rationale.

## Persistence and authorization

- The submission groups versions by product and submitting organization and carries reviewer ownership and the deadline. Each version freezes campaign context, uploaded files, submitted Google Drive URLs, and optional supporting text. Each automated run fetches the current downloadable content for those URLs and records its digest, extracted evidence, and any coverage gaps. Evidence locators identify the corresponding upload or numbered link. Reviewers open the current linked content in Google using its sharing permissions. The submission row serializes version numbering.
- Store the original bytes in PostgreSQL `bytea` with a 5 MiB limit, filename, declared media type, and SHA-256 digest. Upload, version, and audit writes share a transaction, and PostgreSQL backups capture all three. Queries defer the bytes until explicitly requested. The download endpoint requires version access and returns the file as an attachment. Use persistent PostgreSQL storage for deployment.
- Product and policy publication always appends a revision. The product code and category are fixed. An inactive latest policy revision retires its code from future reviews. Each queued run captures an immutable product revision ID and the full applicable policy revisions in a JSONB object keyed by policy code. One PostgreSQL statement selects both. A rerun captures the catalog current at its own queue time.
- Composite foreign keys enforce the product and version boundary for runs, findings, overrides, decisions, and their audit records. Triggers protect uploaded bytes, versions, published revisions, decisions, findings, request receipts, and audit entries. The service serializes execution writes per run and allows one open attempt per version. Stage starts and completions use separate transactions around external calls.
- Asset, version, first run, request receipt, and audit events commit together. Workers claim committed jobs with PostgreSQL row locks. An expired attempt is finalized with its completed stages preserved. An automatic retry records its parent attempt, uses the same captured catalog, and reruns the workflow from the original asset.
- Reviewers control version-specific decisions. Approval cites the latest terminal attempt with the current product revision and scoped policy revisions. Reviewers can resolve individual checks or record a complete manual assessment when automation fails or has incomplete coverage. Human judgments are append-only and scoped to the attempt. A later run, catalog change, or change to the approval's review state flags the prior approval for recheck in the queue. The submission lock serializes revisions with decisions. The version lock serializes approval with reruns and reviewer assessments. Clients send expected decision and review-state IDs to detect concurrent edits.
- Each account has one role. Submitters can submit, revise, and access assets, progress, run states, and decisions for their own organization. Run and stage diagnostics are restricted to reviewers. Reviewers can read submissions and full execution details across organizations, assign reviewers, queue reviews, override findings, and record decisions. Policy administrators publish product and policy revisions. Trusted server worker functions persist automated execution. Access checks run in the server services and the HTTP layer resolves account identity from the database on every authenticated request.
- The demo picker is opt-in with `CLEARPATH_DEMO_MODE=1` and requires a loopback HTTP host and peer. It accepts only the three preset profile IDs and resolves active seeded accounts of the expected role. The browser stores the chosen profile ID for the tab. Use this mode with the fictional local database.
- The Review workspace sidebar link reopens the last campaign successfully loaded for the reviewer account in the current browser. The resume preference stores the submission ID locally. Opening the campaign requires the usual API authorization.
- Local operators issue opaque bearer tokens with `npm run db:token`. PostgreSQL stores their digests. Rotation and account deactivation revoke access. Demo accounts are seeded without credentials. When demo profiles are unavailable, the browser offers bearer sign-in on a secure origin and holds the token in memory. Use HTTPS for bearer credentials in deployment.

See the [review engine interfaces](review-engine.md) and the [fictional compliance assumptions](fictional-compliance.md) for seeded terms and rule scope.

## Implementation conventions

- Keep HTTP validation in FastAPI, review rules in server services, and database writes explicit. Add tables through Alembic as the corresponding feature lands.
- Integrate the OpenAI API in the server with structured output validation. Treat asset text as untrusted content. Save source evidence and policy references so a reviewer can verify each conclusion.
- Keep client routes and the API same-origin. Use typed response contracts and the shared Tailwind components. The design uses a charcoal navigation rail, restrained green accents, and explicit status text alongside color.
- Keep Vitest tests next to client source and pytest tests in `server/tests/`. Exercise business rules with synthetic assets, use a stubbed OpenAI boundary, and use disposable PostgreSQL databases for migration and persistence tests.
