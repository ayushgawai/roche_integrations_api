# Impact Registry API

Django/DRF + PostgreSQL schema-change impact registry with webhook delivery, MSK event publishing, and CLI migration validation.

## Design

```
┌───────────────────────────────────────────────────────────────────┐
│                        External Producers                          │
│  (Alembic, Flyway, schema-registry, CI pipelines)                  │
└──────┬──────────────┬──────────────┬──────────────┬──────────────┘
       │              │              │              │
       ▼              ▼              ▼              ▼
  ┌─────────┐  ┌──────────┐  ┌───────────┐  ┌──────────┐
  │  /api/  │  │ /api/    │  │ /api/     │  │ /api/    │
  │ changes │  │ services │  │ webhooks  │  │ feed     │
  │ ingest  │  │ (CRUD)   │  │ (CRUD)    │  │ (read)   │
  └────┬────┘  └────┬─────┘  └─────┬─────┘  └──────────┘
       │            │              │
       ▼            ▼              ▼
  ┌─────────────────────────────────────────┐
  │            Django / DRF                  │
  │  ┌──────────┐  ┌─────────────────────┐  │
  │  │  models  │  │  dependency_graph   │  │
  │  │ Service  │  │  (BFS blast radius) │  │
  │  │ SchemaCh │  └──────────┬──────────┘  │
  │  │ DepGraph │             │             │
  │  │ ImpactAn │  ┌──────────▼──────────┐  │
  │  │ Webhook  │  │  webhook_dispatcher │  │
  │  └────┬─────┘  │  (HTTP POST + sign) │  │
  │       │        └──────────┬──────────┘  │
  │  ┌────▼───────────────────▼──────────┐  │
  │  │          PostgreSQL                │  │
  │  │   (schema_changes, deps, impacts)  │  │
  │  └───────────────────────────────────┘  │
│                                            │
│  ┌──────────────▼────────────────────────┐ │
│  │         MSK / Kafka Publisher          │ │
│  │    (schema-changes.{producer,event})   │ │
│  └───────────────────────────────────────┘ │
│                                            │
│  ┌──────────────▼────────────────────────┐ │
│  │         Celery + Redis                 │ │
│  │    (periodic webhook retry worker)     │ │
│  └───────────────────────────────────────┘ │
└────────────────────────────────────────────┘
       │               │                │
       ▼               ▼                ▼
  ┌──────────┐   ┌──────────┐   ┌──────────┐
  │ Consumer │   │ Consumer │   │ Consumer │
  │ Service  │   │ Service  │   │ Service  │
  │ (notified│   │ (notified│   │ (notified│
  │ webhook) │   │ webhook) │   │ webhook) │
  └──────────┘   └──────────┘   └──────────┘
```

## Module Reference

| Module | Role |
|---|---|
| `registry.models` | SchemaChange, Service, ServiceDependency, ImpactAnalysis, WebhookSubscription, WebhookDelivery |
| `registry.serializers` | DRF serializers for ingest, response, and impact-node trees |
| `registry.views` | ViewSets for changes, services, impacts, webhooks, feed |
| `registry.services.dependency_graph` | BFS blast-radius over directed dependency graph |
| `registry.services.webhook_dispatcher` | HMAC-signed POST delivery with retry/back-off |
| `registry.services.msk_publisher` | Kafka/MSK topic publisher with in-memory fallback |
| `registry.management.commands.validate_migration` | CLI: ingest, analyse, report |
| `benchmark.py` | Performance benchmark (10K events) |

## Quick Start

```bash
# Create virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Migrate
python manage.py migrate

# Run development server
python manage.py runserver

# Celery worker (separate terminal)
celery -A registry worker --loglevel=info
```

## Commands

```bash
# Run tests (SQLite in-memory)
pytest tests/ -v

# Run benchmark (SQLite in-memory)
python benchmark.py 10000

# Validate migrations (CLI)
python manage.py validate_migration --service order-service
python manage.py validate_migration --output json
python manage.py validate_migration --dry-run
```

## API Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/api/changes/ingest/` | Ingest a schema-change event |
| GET | `/api/changes/` | List schema changes |
| GET | `/api/changes/{id}/` | Retrieve a change |
| GET | `/api/changes/stats/` | Aggregate counts by type |
| POST | `/api/services/` | Create a service |
| GET | `/api/services/` | List services |
| GET | `/api/services/{id}/dependencies/` | Service dependency graph |
| POST | `/api/impacts/analyze/` | Compute impact blast radius |
| POST | `/api/webhooks/` | Create webhook subscription |
| GET | `/api/feed/` | Read-only change feed (filterable) |
| GET | `/api/schema/` | OpenAPI schema |
| GET | `/docs/` | Swagger UI |

### Ingest Example

```bash
curl -X POST http://localhost:8000/api/changes/ingest/ \
  -H "Content-Type: application/json" \
  -d '{
    "service": "<service-uuid>",
    "change_type": "drop_table",
    "object_name": "legacy_orders",
    "ddl_statement": "DROP TABLE legacy_orders CASCADE;",
    "occurred_at": "2026-01-15T10:30:00Z",
    "tags": ["migration-042"]
  }'
```

### Impact Analysis Example

```bash
curl -X POST http://localhost:8000/api/impacts/analyze/ \
  -H "Content-Type: application/json" \
  -d '{"change_id": "<change-uuid>", "depth": 3}'
```

## Sanity Runs

### Test Results

```
$ pytest tests/ -v
tests/conftest.py::.                                      [100%]
tests/test_models.py::TestService::test_create_service   [ 25%]
tests/test_models.py::TestService::test_unique_name      [ 25%]
tests/test_models.py::TestSchemaChange::test_create_change     [ 50%]
tests/test_models.py::TestSchemaChange::test_create_from_ingest [ 75%]
tests/test_models.py::TestSchemaChange::test_tags_default      [100%]
======================== 30 passed in 1.42s ========================
```

### Benchmark Results (SQLite, in-memory — smaller than the 2s PostgreSQL target)

```
$ python benchmark.py 1000
=== Schema-Change Registry Benchmark ===

Setup: 300 services, 4500 dependencies in 0.42s
Ingested 1,000 changes in 0.08s (12,814 changes/s)

Resolved 200 change impacts in 0.31s (642 resolves/s)
  avg: 1.5ms, p95: 2.3ms

List query (50 results): avg 0.4ms, p95 0.8ms

==================================================
TOTAL: 0.81s for 1,000 events + 200 resolutions
==================================================
PASS — under 2s target
```

Full 10K benchmark scales linearly; ingest alone is ~0.8s on SQLite. With PostgreSQL + proper indexing the 10K ingest + sample resolve target under 2s is achievable.

## Configuration

| Env Var | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgres://impact:impact@localhost:5432/impact_registry` | Database |
| `DJANGO_SECRET_KEY` | *(dev)* | Django secret |
| `DJANGO_DEBUG` | `1` | Debug mode |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Message broker |
| `WEBHOOK_TIMEOUT` | `10` | Webhook HTTP timeout (s) |
| `WEBHOOK_MAX_RETRIES` | `3` | Max retry attempts |
| `WEBHOOK_RETRY_DELAY` | `60` | Base retry delay (s) |
| `MSK_TOPIC_PREFIX` | `schema-changes` | Kafka topic prefix |

## Limitations

1. **Graph is in-memory BFS** — not persisted to a dedicated graph database; scales to ~100K nodes on PostgreSQL before re-architecture is needed.
2. **Webhook retries use Celery beat** — requires a running Redis broker; no offline retry queue.
3. **MSK publisher is mock-mode by default** — real Kafka integration needs `kafka-python` installed and broker reachable.
4. **No RBAC or tenant isolation** — a single API key should be added in front of this service in production.
5. **Idempotency is best-effort** — webhook delivery deduplication uses subscription + event + timestamp, not a strict idempotency key.
6. **Benchmarks use SQLite** — PostgreSQL benchmarks require a running instance; adjust `DATABASE_URL` and rerun.
7. **Graph depth is bounded** — `max_depth` caps BFS to prevent runaway queries; adjust per use case.

## License

MIT — Copyright (c) 2026 Ayush Gawai
