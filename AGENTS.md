# Working on ClearPath

ClearPath is a take-home MVP for reviewing financial marketing assets. Prioritize evidence-backed automated checks and the reviewer workspace.

- Read [Architecture](docs/architecture.md) and [Build plan](docs/build-plan.md) before changing product behavior. The architecture document identifies which capabilities the foundation implements.
- Run root npm scripts. Use `npm run setup` for dependencies, `npm run dev` for local work, `npm run check` before handoff, and `npm run build` followed by `npm start` to verify production serving.
- Keep React, TypeScript, Vite, and Tailwind in `frontend/`. Use existing design tokens and components. Keep FastAPI routes under `/api` and use relative API URLs in the browser. Update the production entry routes and their tests when adding a new top-level screen.
- Keep SQLAlchemy models, settings, and OpenAI access in `backend/`. Put schema changes in Alembic revisions, register model metadata in the migration environment, and exercise changes on disposable PostgreSQL databases.
- The root `.env` is server configuration. Keep live credentials out of tracked files and all secrets out of browser code, responses, logs, and fixtures. Use fake credentials and stub the model boundary in tests.
- Treat asset versions as immutable. Tie findings, review runs, overrides, and decisions to their specific versions. Record reruns and reviewer decisions in the audit trail. The reviewer controls approval.
- Keep the app a single deployable unit. Introduce new infrastructure only when a product requirement needs it.
