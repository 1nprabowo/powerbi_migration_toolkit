# Documentation Index — Power BI Migration Toolkit

**Generated:** 2026-05-15 | **Scan:** Deep (initial scan) | **Project type:** Python Data Pipeline

---

## Project Overview

- **Type:** Python monolith, phase-based data pipeline / CLI tool
- **Primary language:** Python 3.11 (conda env: `pbi-migration`)
- **Architecture:** Phase-based ETL pipeline with CLI orchestration
- **Entry point:** `python -m pipelines.run_wave --wave wave1`

---

## Generated Documentation

| Document | Description |
|---|---|
| [Project Overview](./project-overview.md) | Purpose, tech stack summary, repository structure, reuse guide |
| [Architecture](./architecture.md) | Module responsibilities, auth design, retry strategy, config pipeline, exception hierarchy, testing layout |
| [Source Tree Analysis](./source-tree-analysis.md) | Annotated directory tree, critical folder summaries, all CLI entry points |
| [Development Guide](./development-guide.md) | Environment setup, CLI commands, sequencing rules, testing, logging, common issues |
| [Data Models](./data-models.md) | All CSV schemas — input mappings and output files; Power BI API endpoints |

---

## Existing Documentation

| Document | Description |
|---|---|
| [README.md](../README.md) | Quick start, project structure overview, critical sequencing rules |
| [Project Context](../_bmad-output/project-context.md) | AI agent rules: critical patterns, Python rules, API rules, migration sequencing |
| [Architecture (planning)](../_bmad-output/planning-artifacts/architecture.md) | Solution design decisions from BMad planning phase |
| [PRD](../_bmad-output/planning-artifacts/prd.md) | Product Requirements Document |
| [Deferred Work](../_bmad-output/implementation-artifacts/deferred-work.md) | Known limitations and deferred backlog items |

---

## Getting Started

### New to the project?

1. Read [Project Overview](./project-overview.md) for context and scope
2. Read [Architecture](./architecture.md) for system design and patterns
3. Follow [Development Guide](./development-guide.md) for environment setup

### Setting up for a new client migration?

1. [Development Guide → Adding a New Project](./development-guide.md#adding-a-new-project)
2. [Data Models](./data-models.md) for mapping CSV schemas
3. [Source Tree Analysis](./source-tree-analysis.md) for entry point commands

### Debugging an issue?

- [Architecture → Exception Hierarchy](./architecture.md#exception-hierarchy)
- [Development Guide → Common Issues](./development-guide.md#common-issues)
- [Architecture → HTTP Retry Strategy](./architecture.md#http-retry-strategy)

---

## Key Rules (Quick Reference)

- **Always run from project root:** `cd /path/to/powerbi_migration_toolkit`
- **Always use module syntax:** `python -m fase3_migration.migrate_datasets` (not `python fase3_migration/migrate_datasets.py`)
- **DRY RUN first:** `api.dry_run: true` is the default — never execute live without reviewing dry-run output
- **Migration order:** Datasets → Reports → Dashboards → Connections → Access
- **Never use msal:** Use `src.auth.get_headers(cfg, tenant_key=...)` for all API calls
- **Secrets in env vars:** `PBI_SOURCE_SECRET`, `PBI_TARGET_SECRET` — never commit to git
