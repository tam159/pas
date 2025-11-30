# General Project Information
- Profile Analysis System leveraging GenAI/LLM for candidate classification
- Monorepo: backend (Python/FastAPI) + frontend (Next.js)
- Two-stage classification: embeddings filtering → LLM evaluation

# Tech Stack
## Backend
- Python 3.13, FastAPI, SQLModel, Celery, PostgreSQL 17 + pgvector, OpenAI
- Package manager: `uv` (not pip/poetry)
## Frontend
- Next.js 15, TypeScript 5.x, React 19, Tailwind CSS 4.x, shadcn/ui
- Package manager: `pnpm` (not npm/yarn)

# Development Workflow

## Local Development Environment
**IMPORTANT: Always use Docker Compose for local development.**
- All services run in containers (API, worker, database, Redis, frontend)
- For debugging or investigation, ALWAYS use `docker logs` to check service logs
- Do NOT run services directly on host machine unless explicitly requested

## After Editing Files
**ALWAYS run before committing:**
```bash
# From project root
pre-commit run --all-files
```
This runs:
- Backend: ruff format, ruff check, pyright
- Frontend: ESLint, Prettier, TypeScript type-check
- Security: gitleaks

## Local Debugging
**Check service logs (ALWAYS use these for investigation):**
```bash
docker logs pas-api      # Backend API
docker logs pas-worker   # Celery worker
docker logs pas-db       # PostgreSQL
docker logs pas-redis    # Redis
docker logs pas-frontend # Next.js
```

**Follow logs in real-time:**
```bash
docker logs -f pas-api    # Follow API logs
docker logs -f pas-worker # Follow worker logs
```

**Database access:**
```bash
docker exec -it pas-db psql -U postgres -d pas
```

## Common Commands
**Backend:**
```bash
cd backend
uv sync                           # Install dependencies
uv run uvicorn app.main:app --reload  # Run API locally
uv run celery -A app.core.celery_app worker --loglevel=info  # Run worker
```

**Frontend:**
```bash
cd frontend
pnpm install                      # Install dependencies
pnpm dev                          # Run dev server
pnpm quality                      # Run all quality checks (lint, format, type-check)
```

**Docker:**
```bash
docker compose up -d              # Start all services
docker compose down               # Stop all services
docker compose restart pas-worker # Restart specific service
```

# Critical Technical Notes

## Database
- Database name: `pas`
- Port: 5439 in host machine (mapped from 5432 in docker container)
- Always use `datetime.utcnow()` not `datetime.now(UTC)` for PostgreSQL compatibility

## CSV Handling
- Must use `df.fillna("")` to replace NaN values before JSON serialization
- Multiline fields require: `pd.read_csv(csv_path, on_bad_lines='skip', encoding='utf-8')`

## Code Quality
**Backend:**
- Pyright runs via `uv run pyright` in pre-commit (local hook, not remote)
- Ruff has 30+ ignore rules in `backend/pyproject.toml` for practical development

**Frontend:**
- ESLint with Next.js and TypeScript best practices
- Prettier with Tailwind CSS plugin for consistent formatting
- TypeScript strict mode with `noUncheckedIndexedAccess`
- Pre-commit runs: lint, format, type-check

**General:**
- Pre-commit excludes `*.svg` and `*.csv` files from formatting

## Architecture
- Embeddings: OpenAI `text-embedding-3-small` (1536 dimensions)
- LLM: `gpt-4o` with structured JSON output
- Vector search: pgvector with cosine similarity, IVFFlat index
- Progress tracking: SSE via Redis pub/sub
- Task queue: Celery with Redis broker

# Important Instructions
Do what has been asked; nothing more, nothing less.
NEVER create files unless they're absolutely necessary for achieving your goal.
ALWAYS prefer editing an existing file to creating a new one.
NEVER proactively create documentation files (*.md) or README files. Only create documentation files if explicitly requested by the User.
