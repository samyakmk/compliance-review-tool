# ClearPath

ClearPath helps financial marketing and compliance teams review marketing assets against approved claims, disclosures, and policy requirements. FastAPI accepts assets and runs seven evidence-backed checks in the background, with execution history stored in PostgreSQL. The submission portal, queue, review workspace, and policy library use persisted application data.

## Local development

Use Node.js 20.19+, 22.13+, or 24+ and Python 3.12+. Run these commands from the repository root.

```sh
npm run setup
```

Open [ClearPath](http://127.0.0.1:5173) after configuring and seeding PostgreSQL below. The [FastAPI documentation](http://127.0.0.1:8000/api/docs) is available while the server is running. For a specific Python interpreter, set `PYTHON_BIN` before the first setup. Setup installs the locked npm workspace and creates a Python virtual environment at `server/.venv`.

| Command | Purpose |
| --- | --- |
| `npm run setup` | Install client and server dependencies |
| `npm run dev` | Run Vite with hot reload and FastAPI with its review worker on port 8000 |
| `npm run build` | Type-check and build the client into `client/dist` |
| `npm start` | Serve the built client and FastAPI with its review worker on port 8000 |
| `npm test` | Run Vitest and pytest |
| `npm run lint` | Run ESLint and Ruff |
| `npm run typecheck` | Run TypeScript and mypy |
| `npm run check` | Run lint, type checks, and tests |
| `npm run db -- upgrade head` | Apply Alembic migrations |
| `npm run db:seed -- --demo` | Load the fictional catalog, accounts, and example reviews |
| `npm run db:token -- <email>` | Rotate an active account's bearer token |
| `npm run db:test` | Run PostgreSQL integration tests |

## Server configuration

The server reads the ignored repository root `.env`, with process variables taking precedence. Copy `.env.example` to `.env` for a fresh setup and set `DATABASE_URL` to a running PostgreSQL database your migration role owns. A local example is `postgresql+psycopg://localhost/clearpath`. Set `CLEARPATH_DEMO_MODE=1` in the local configuration to enable the demo profile picker. Set `OPENAI_API_KEY` in the server configuration to complete automated reviews of new uploads and reruns.

```sh
npm run db -- upgrade head
npm run db:seed -- --demo
npm run dev
```

The seed includes an internal personal-loan email with high-severity findings, a mortgage landing page with an unverified disclosure, and an approved affiliate newsletter. The examples are persisted and can be opened without an OpenAI key. Seeding again preserves existing records and creates no duplicate examples. Run `npm run db:seed` for catalog and accounts only.

### Try the submission and review workflow

Open [ClearPath](http://127.0.0.1:5173/) and choose a preset profile. The browser remembers your choice for the tab. Use **Log out** in the sidebar to return to the profile picker and choose another role.

1. Choose **Submitter** and upload a PDF, PNG, JPEG, or UTF-8 text asset up to 5 MiB. Open **Track this submission** and save the status link.
2. Switch to **Reviewer** and open the submission from the queue. Inspect the original, evidence, requirements and execution history. You can dismiss or reinstate a finding with rationale, rerun checks, or escalate the version. Choose **Request changes** and name the copy to edit, where it appears and what the submitter should change.
3. Switch back to **Submitter** and reopen the saved link. Read the decision and use **Upload a revision** to submit updated creative. Every revision starts its own automated review and awaits its own decision.
4. Switch to **Reviewer**, open the latest version, and choose **Compare versions**. Review added and removed extracted copy, inspect originals side by side, and check resolved, persistent and new findings. Select any earlier version to see its decision, asset and attempts. Open **Audit trail** for the chronological record across versions.
5. Record **Approve** on the latest version. Switch back to **Submitter** to confirm that version is approved. If you upload another revision, the approved version stays in history and the new version awaits review.

The **Reviewer** profile can search the policy library and open a cited revision directly from a finding. The **Policy Administrator** profile can add products, edit terms, claims, and disclosures, publish policy revisions, and retire outdated policies. New submissions and reviewer-requested reruns capture the latest applicable revisions. Earlier attempts and automatic retries retain their original catalog.

The picker is intended for the fictional local database and is available only on localhost. API integrations can still use bearer tokens issued with `npm run db:token -- <email>`. If the model is unavailable, the asset and submission are saved and the worker reports the failure.

Set `CLEARPATH_TEST_DATABASE_URL` to a PostgreSQL test database where your role can create schemas. Each integration test creates and drops its own disposable schema and runs the migrations in it. Both `npm run db:test` and `npm run check` include these tests when the variable is set. The health endpoint and unit tests work without PostgreSQL or OpenAI credentials.

See the [review API contracts](docs/review-api.md), [review engine interfaces](docs/review-engine.md), [architecture](docs/architecture.md), [fictional compliance assumptions](docs/fictional-compliance.md), and [build plan](docs/build-plan.md).
