---
name: skill-selector
description: >
  Analyze task requirements, inspect all available skills in the workspace and plugins,
  and select single or multiple relevant skills needed to complete the task.
  Use at task initiation, when starting non-trivial tasks, when deciding which skills
  apply, or when prompted to pick, find, or select skills.
---

# Skill Selector

Systematic workflow to evaluate task requirements, discover available skills, and select single or multiple skills to guide task execution in `personal-ai-backend` (FastAPI + SQLAlchemy + PostgreSQL + `uv`).

## When to Run

- At the start of new tasks or features before writing code.
- When a task spans multiple dimensions (e.g., new FastAPI route + dependency + Pydantic schema + tests + explaining how it works).
- When the user asks to pick, find, recommend, or load skills.
- After adding or upgrading dependencies in `pyproject.toml` (check for newly bundled library skills).
- When hitting unexpected domain-specific hurdles mid-task.

---

## Selection Workflow

### 1. Analyze Task Requirements

Break the task into technical dimensions relevant to this repository:

- **API & Routing:** FastAPI path operations, `APIRouter` setup (`app/api/router.py`, `app/api/routes/`), OpenAPI metadata, streaming (SSE/JSONL/bytes), request body limits, upgrading older FastAPI patterns.
- **Dependencies & Configuration:** `typing.Annotated` + `Depends()` (`app/api/dependencies.py`), lifespan resources, `pydantic-settings` config (`app/core/config.py`).
- **Validation & Serialization:** Pydantic models (`app/schemas/`), request/parameter models, response types and `response_model`.
- **Database & ORM:** SQLAlchemy 2.x engine/sessions (`app/core/database.py`), models (`app/models/`), PostgreSQL 16 + `psycopg` v3, health checks.
- **Services & Business Logic:** Service layer (`app/services/`) keeping route handlers thin.
- **Testing & Quality:** Unit, integration, or end-to-end tests, test cases, coverage, TDD, regression tests, bug fixes, and failing tests (`unittest` + `TestClient` in `tests/`, `dependency_overrides`).
- **Ops:** `uv` tooling, `Dockerfile` / `docker-compose.yml`.
- **Learning & Code Explanations:** "How does X work", walkthroughs, mental models, `docs/` and `concepts/` notes.
- **Skill Management:** Discovering, installing, checking, or repairing package-bundled skills via `library-skills`.
- **Communication Mode:** Active voice/brevity modifiers (e.g., `caveman`).

### 2. Inspect Available Skills

Scan available skill sources:

- Workspace skills: `.agents/skills/` (check `skills-lock.json` for externally installed skills and symlinks managed by `library-skills`).
- Package-bundled skills: Run `uvx library-skills scan --json` or `uvx library-skills list` if dependencies changed.
- Installed plugin & global skills exposed in the current agent session.
- Review each candidate skill's frontmatter `name` and `description`.

### 3. Match and Select Skills

Apply selection rules:

- **Single vs. Multi-skill:** Combine skills when a task spans domains.
  - _Example:_ Adding a new FastAPI endpoint with typed request/response schemas and `get_db` dependency requires:
    `fastapi` (patterns for `Annotated`, `APIRouter`, responses, dependencies).
  - _Example:_ Adding a FastAPI endpoint with tests, fixing a reported bug, or debugging failing route tests requires:
    `fastapi` + `writing-tests` (and never weaken assertions to get a green run).
  - _Example:_ Implementing a FastAPI endpoint and explaining how the dependency injection flow works requires:
    `fastapi` + `code-concept-explainer`.
  - _Example:_ Upgrading `fastapi` or `sqlalchemy` and checking for new official guidance requires:
    `library-skills` (+ `fastapi` if FastAPI code changes).
- **Rule of Specificity:** Prefer narrower, library-official, or repo-tailored skills over generic ones.
- **Communication Mode:** Always retain active communication skills (e.g., `caveman`) until the user turns them off.
- **Honest Gaps:** If a task needs a domain with no installed skill yet (e.g., Alembic migrations, SQLAlchemy patterns, auth/JWT), note the gap instead of assuming nonexistent skills. Check `uvx library-skills list` or available marketplace plugins if helpful.

### 4. Load Selected Skills

For each selected skill:

- Read its `SKILL.md` (and any referenced files in `references/` when relevant).
- Extract mandatory rules, code patterns, and constraints.
- Announce selected skills tersely to the user before executing.

### 5. Dynamic Re-evaluation

If task scope changes or new requirements appear mid-implementation (e.g., hitting failing tests, switching from coding to writing tests or explaining a concept, or discovering a broken skill symlink), pause and evaluate whether an additional skill should be loaded.

---

## Skill Selection Matrix (Repository Quick Reference)

| Task Domain                                                             | Primary Skill(s)         | Secondary / Complementary Skill(s)                        |
| :---------------------------------------------------------------------- | :----------------------- | :-------------------------------------------------------- |
| FastAPI Routes, `APIRouter`, Streaming, OpenTelemetry                   | `fastapi`                | `writing-tests` (for tests or bug fixes)                  |
| Dependencies (`Annotated`, `Depends`, `scope="lifespan"`)               | `fastapi`                | —                                                         |
| Pydantic Request/Response/Parameter Models                              | `fastapi`                | —                                                         |
| FastAPI Upgrades / Legacy Pattern Fixes                                 | `fastapi`                | `library-skills`                                          |
| Unit / Integration / E2E Tests, Coverage, TDD, Failing Tests, Bug Fixes | `writing-tests`          | `fastapi` (for FastAPI routes / `TestClient` / overrides) |
| Explaining Code, Architecture, Flows, or Packages                       | `code-concept-explainer` | `fastapi` (for FastAPI internals)                         |
| Discovering / Installing / Checking Package Skills                      | `library-skills`         | —                                                         |
| Terse / Token-Efficient Responses                                       | `caveman`                | —                                                         |

> Note: Keep this table aligned with `.agents/skills/` whenever skills are added, removed, or installed via `library-skills`.
