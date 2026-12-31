# ClearPath

ClearPath helps financial marketing and compliance teams review marketing assets against approved claims, disclosures, and policy requirements. This foundation includes a navigable submission portal, queue, review workspace, and policy library with fictional examples.

## Local development

Use Node.js 20.19+, 22.13+, or 24+ and Python 3.12+. Run these commands from the repository root.

```sh
npm run setup
npm run dev
```

Open [ClearPath](http://127.0.0.1:5173) or the [FastAPI documentation](http://127.0.0.1:8000/api/docs). For a specific Python interpreter, set `PYTHON_BIN` before the first setup. Setup installs the locked npm workspace and creates a Python virtual environment at `backend/.venv`.

| Command | Purpose |
| --- | --- |
| `npm run setup` | Install frontend and backend dependencies |
| `npm run dev` | Run Vite with hot reload and FastAPI on port 8000 |
| `npm run build` | Type-check and build the frontend into `frontend/dist` |
| `npm start` | Serve the built frontend and API together on port 8000 |
| `npm test` | Run Vitest and pytest |
| `npm run lint` | Run ESLint and Ruff |
| `npm run typecheck` | Run TypeScript and mypy |
| `npm run check` | Run lint, type checks, and tests |

## Server configuration

The backend reads the repository root `.env`. Process environment variables take precedence. The shell and initial checks run without PostgreSQL or OpenAI credentials.

- Use `.env.example` as the template for a new local `.env`. Set `OPENAI_API_KEY` in the ignored `.env` or the server process environment for server-side OpenAI requests.
- `DATABASE_URL` is required for Alembic. Use a local PostgreSQL database, for example `postgresql+psycopg://localhost/clearpath`.

Apply the migration baseline to a configured database with `npm run db -- upgrade head`. Preview its PostgreSQL SQL with `npm run db -- upgrade head --sql`.

See [Architecture](docs/architecture.md) for the domain, lifecycle, and directory layout, and [Build plan](docs/build-plan.md) for the full MVP roadmap.
