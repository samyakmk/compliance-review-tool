# ClearPath — MVP Build Plan

## 1. Foundation

- **Client** — React, TypeScript, Vite, Tailwind CSS.
- **Server** — Python and FastAPI.
- **Database** — PostgreSQL with SQLAlchemy and Alembic.
- **AI** — OpenAI API with structured outputs and document analysis.
- **Build and execution** — npm from the repository root.

## 2. Build the core data layer

Create fictional ClearPath data covering:

- Personal loans, credit cards, and mortgage prequalification.
- Approved product terms, claims, and disclosures.
- Regulatory and internal compliance rules.
- Marketing assets, submissions, versions, and review history.
- Internal marketing teams and affiliate partners.

## 3. Build the automated review engine

On submission, execute a documented sequence of checks.

| Step | Automated action |
|---|---|
| 1 | Extract content from the marketing asset |
| 2 | Identify applicable policies and requirements |
| 3 | Verify claims and product terms |
| 4 | Check required disclosures |
| 5 | Identify potentially misleading content |
| 6 | Generate findings with evidence and suggested corrections |
| 7 | Prioritize issues and prepare a review summary |

Persist each step's inputs, results, status, and supporting evidence.

## 4. Build the application

Four primary screens:

- **Submission portal** — Upload content and provide campaign context.
- **Review queue** — Prioritized submissions, statuses, deadlines and ownership.
- **Review workspace** — Asset preview, automated findings, evidence, execution history and human decisions.
- **Policy library** — Manage approved product terms, disclosures and compliance rules.

## 5. Complete the review lifecycle

- Reviewers can approve, request changes with rationale, or escalate the current version.
- Reviewers can dismiss or reinstate findings and queue a new review attempt.
- Submitters can read version feedback and upload revised creative from submission status. Uploads queue automated checks, and reviewers can compare original assets, extracted copy and completed findings across versions.
- Version history retains earlier decisions, review runs and overrides. A reviewer-only audit trail shows who acted, when, and the recorded rationale.

See the [profile-switch walkthrough](../README.md#try-the-submission-and-review-workflow) and [review API contracts](review-api.md).

## 6. Verify, demonstrate and deploy

- Seed realistic compliant, noncompliant, and ambiguous marketing assets.
- Test the complete submission-to-approval workflow.
- Demonstrate throughput improvements using review duration, revisions, and manual actions required.
- Deploy the application and publish the GitHub repository.

**Build priority** — Make the automated review engine and human supervisory workspace exceptional. The remaining functionality supports that core experience.
