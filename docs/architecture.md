# ClearPath architecture

## Foundation

React and TypeScript render four routes with fictional examples. Vite proxies relative `/api` requests to FastAPI in development. After the build, FastAPI serves the frontend and API on one origin, including direct entry to each screen. `GET /api/health` checks that the API process is responding.

The backend owns server configuration, SQLAlchemy metadata, the PostgreSQL driver, Alembic migration history, and the OpenAI SDK dependency. The baseline records the start of migration history. The core data layer, live OpenAI review execution, and human decisions are subsequent stages.

| Directory | Responsibility |
| --- | --- |
| `frontend/src/pages/` | Submission portal (`/submit`), review queue (`/queue`), review workspace (`/reviews/:submissionId`), and policy library (`/policies`) |
| `frontend/src/components/` | Shared presentation components |
| `frontend/src/demo.ts` | Fictional assets, submissions, and review results |
| `frontend/src/styles.css`, `frontend/tailwind.config.js` | Shared typography, color tokens, panels, controls, and focus states |
| `backend/app/` | FastAPI entry points, server configuration, and SQLAlchemy metadata |
| `backend/migrations/` | Alembic configuration and revisions |
| `backend/tests/` | API and configuration tests |
| `scripts/` | npm entry point for the repository-local Python environment |

## Domain terms

| Term | Meaning |
| --- | --- |
| Product | Personal loan, credit card, or mortgage prequalification offering with approved terms |
| Marketing asset | Content submitted by an internal marketing team or affiliate partner |
| Submission | Review request with campaign, product, channel, submitter, ownership, and deadline |
| Asset version | Immutable asset content and campaign context captured for a submission or revision |
| Policy | Versioned approved term, required disclosure, or internal or regulatory rule |
| Review run | One execution of automated checks for a specific asset version |
| Review step | One check with recorded inputs, results, status, and evidence |
| Finding | Severity, reasoning, policy reference, evidence, and a suggested correction |
| Decision | Human approval, request for changes, or escalation for an asset version |

## Review lifecycle

1. The submission portal captures the asset and campaign context and creates an immutable asset version. The queue shows ownership, deadlines, and the status of the latest version.
2. An automated run extracts content, identifies applicable policies, verifies claims and product terms, checks disclosures, flags potentially misleading content, generates findings, and prioritizes issues in a summary. Persist the policy versions and each step’s inputs, results, status, and evidence. Record failures so a reviewer can see what completed and request a rerun.
3. The review workspace pairs the asset with evidence, suggested corrections, and execution history. A reviewer can override a finding with a reason, approve the version, request changes, or escalate. Record the actor, time, and rationale for each action.
4. A revision creates a new version that can be compared with earlier versions. A rerun creates a new review run. Preserve previous findings, overrides, and decisions. Approval applies only to the version selected by the reviewer.

## Implementation conventions

- Keep HTTP validation in FastAPI, review rules in backend services, and database writes explicit. Add tables through Alembic as the corresponding feature lands.
- Integrate the OpenAI API in the backend with structured output validation. Treat asset text as untrusted content. Save source evidence and policy references so a reviewer can verify each conclusion.
- Keep client routes and the API same-origin. Use typed response contracts and the shared Tailwind components. The design uses a charcoal navigation rail, restrained green accents, and explicit status text alongside color.
- Keep Vitest tests next to frontend source and pytest tests in `backend/tests/`. Exercise business rules with synthetic assets, use a stubbed OpenAI boundary, and use disposable PostgreSQL databases for migration and persistence tests.
