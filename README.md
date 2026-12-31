# ClearPath

ClearPath helps financial marketing and compliance teams review marketing assets against approved claims, disclosures, and policy requirements. FastAPI accepts assets and runs seven evidence-backed checks in the background, with execution history stored in PostgreSQL. The submission portal, queue, review workspace, and policy library screens use fictional examples.

## Local development

Use Node.js 20.19+, 22.13+, or 24+ and Python 3.12+. Run these commands from the repository root.

```sh
npm run setup
npm run dev
```

Open [ClearPath](http://127.0.0.1:5173) or the [FastAPI documentation](http://127.0.0.1:8000/api/docs). For a specific Python interpreter, set `PYTHON_BIN` before the first setup. Setup installs the locked npm workspace and creates a Python virtual environment at `server/.venv`.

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
| `npm run db:seed` | Load missing fictional catalog, organization, and account data |
| `npm run db:token -- <email>` | Rotate an active account's bearer token |
| `npm run db:test` | Run PostgreSQL integration tests |

## Server configuration

The server reads the ignored repository root `.env`, with process variables taking precedence. Use `.env.example` for a new file and set `DATABASE_URL` to a PostgreSQL database the migration role owns. A local example is `postgresql+psycopg://localhost/clearpath`. Keep `OPENAI_API_KEY` in the same server configuration.

```sh
npm run db -- upgrade head
npm run db:seed
npm run db -- check
```

The seed command adds missing fictional product, policy, and organization records plus five demo accounts. It preserves existing catalog revisions. To try the authenticated identity endpoint, issue a token locally and pass it as an Authorization bearer credential. Rotating a token invalidates the previous one.

```sh
clearpath_token=$(npm run --silent db:token -- reviewer@clearpath.example)
curl -H "Authorization: Bearer $clearpath_token" http://127.0.0.1:8000/api/auth/me
unset clearpath_token
```

Set `CLEARPATH_TEST_DATABASE_URL` to a PostgreSQL test database where your role can create schemas. Each integration test creates and drops its own disposable schema and runs the migrations in it. Both `npm run db:test` and `npm run check` include these tests when the variable is set. The demo screens, health endpoint, and other tests work without PostgreSQL or OpenAI credentials.

See the [review API contracts](docs/review-api.md), [review engine interfaces](docs/review-engine.md), [architecture](docs/architecture.md), [fictional compliance assumptions](docs/fictional-compliance.md), and [build plan](docs/build-plan.md).
