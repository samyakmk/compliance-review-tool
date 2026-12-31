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

The demo seed provides nine fictional campaigns across personal loans, credit cards, and mortgage prequalification. It includes eight visual assets, version histories, and automated evidence available offline. Re-running the seed preserves existing records. Run `npm run db:seed` for catalog and accounts only.

### Try the submission and review workflow

Open [ClearPath](http://127.0.0.1:5173/) and choose a preset profile. Submitters find their organization's work in **My submissions**. Reviewers can open **Operational metrics** in the queue alongside the seeded campaigns. Policy Administrators publish changes from **Policy library**. Use **Log out** in the sidebar to switch profiles.

The [demo walkthrough](docs/demo-walkthrough.md) includes upload-ready assets, a live submission-to-approval script, examples for the offline path, and the definitions behind the throughput report.

The picker is intended for the fictional local database and is available only on localhost. If the model is unavailable, the asset and submission are saved and the worker reports the failure.

## Production serving

Set `CLEARPATH_DEMO_MODE=0`, configure a persistent PostgreSQL database and the server's OpenAI key, and run `npm run db -- upgrade head`. Build with `npm run build` and serve the client and worker together with `npm start`. The server listens on loopback port 8000 by default. Pass `--host` and `--port` after `npm start --` when the deployment requires a different bind address. Use an HTTPS origin for browser and API access.

Operators issue an active account's bearer token with `npm run db:token -- <email>`. Enter the token on the browser sign-in screen or use it in the API Authorization header. Browser sign-in keeps the token in memory for the current page session. Reloading the page or logging out requires a new sign-in.

Set `CLEARPATH_TEST_DATABASE_URL` to a PostgreSQL test database where your role can create schemas. Each integration test creates and drops its own disposable schema and runs the migrations in it. Both `npm run db:test` and `npm run check` include these tests when the variable is set. The health endpoint and unit tests work without PostgreSQL or OpenAI credentials.

See the [review API contracts](docs/review-api.md), [review engine interfaces](docs/review-engine.md), [architecture](docs/architecture.md), [fictional compliance assumptions](docs/fictional-compliance.md), and [build plan](docs/build-plan.md).
