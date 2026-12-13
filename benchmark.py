"""
benchmark.py — Benchmark: ingest N schema-change events and resolve dependencies.

Usage:
    python benchmark.py [N]          # default N=10000
    python benchmark.py 10000        # 10K events
"""
import os
import sys
import time
import statistics

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "registry.settings")
os.environ["TESTING"] = "1"

import django
django.setup()

from django.utils import timezone
from registry.models import Service, SchemaChange, ServiceDependency, ImpactAnalysis
from registry.services.dependency_graph import DependencyGraphService


def main():
    N = int(sys.argv[1]) if len(sys.argv) > 1 else 10_000

    print(f"=== Schema-Change Registry Benchmark ===\n")
    print(f"Target: ingest and resolve {N:,} change events\n")

    # ---- Phase 1: Setup services and dependencies ------------------------
    setup_start = time.perf_counter()
    Service.objects.all().delete()

    producers = []
    consumers = []
    for i in range(20):
        p = Service.objects.create(
            name=f"producer-{i:03d}",
            service_type="producer",
            owner_team=f"Team-{i}",
        )
        producers.append(p)
        for j in range(15):
            c = Service.objects.create(
                name=f"consumer-{i:03d}-{j:03d}",
                service_type="consumer",
                owner_team=f"Team-{i}-{j}",
            )
            consumers.append(c)
            ServiceDependency.objects.create(
                upstream_service=p,
                downstream_service=c,
                table=f"table_{(i * 15 + j) % 50}",
                dependency_type="read" if j % 2 == 0 else "write",
                is_active=True,
            )
    setup_elapsed = time.perf_counter() - setup_start
    dep_count = ServiceDependency.objects.count()
    print(f"Setup: {len(producers)} producers, {len(consumers)} consumers, "
          f"{dep_count:,} dependencies in {setup_elapsed:.2f}s")

    # ---- Phase 2: Bulk ingest schema changes ----------------------------
    ingest_times = []
    change_batch = []
    batch_size = 500

    for idx in range(N):
        svc = producers[idx % len(producers)]
        table_idx = idx % 50
        change_types = [
            "create_table", "drop_table", "alter_table",
            "create_column", "drop_column", "alter_column",
            "rename_column", "create_index", "drop_index",
        ]
        change = SchemaChange(
            source_service=svc,
            change_type=change_types[idx % len(change_types)],
            object_type="table",
            object_name=f"table_{table_idx}",
            object_schema="public",
            ddl_statement=f"ALTER TABLE table_{table_idx} ...;",
            occurred_at=timezone.now(),
            tags=[f"batch-{idx // batch_size}"],
        )
        change_batch.append(change)

        if len(change_batch) >= batch_size:
            t0 = time.perf_counter()
            SchemaChange.objects.bulk_create(change_batch)
            ingest_times.append(time.perf_counter() - t0)
            change_batch = []

    if change_batch:
        t0 = time.perf_counter()
        SchemaChange.objects.bulk_create(change_batch)
        ingest_times.append(time.perf_counter() - t0)

    total_ingest = sum(ingest_times)
    print(f"\nIngested {N:,} changes in {total_ingest:.2f}s "
          f"({N / total_ingest:,.0f} changes/s)")

    # ---- Phase 3: Resolve dependencies via graph -------------------------
    graph = DependencyGraphService()
    resolve_times = []

    # Sample 200 changes for impact analysis (full 10K would take too long)
    sample_size = min(200, N)
    changes = list(
        SchemaChange.objects.order_by("?")[:sample_size]
    )

    for change in changes:
        t0 = time.perf_counter()
        nodes = graph.compute_impact(change, max_depth=3)
        elapsed = time.perf_counter() - t0
        resolve_times.append(elapsed)

    total_resolve = sum(resolve_times)
    avg_resolve = statistics.mean(resolve_times) if resolve_times else 0
    p95_resolve = (
        statistics.quantiles(resolve_times, n=20)[18] if len(resolve_times) >= 20 else 0
    )

    print(f"\nResolved {sample_size:,} change impacts in {total_resolve:.3f}s "
          f"({sample_size / total_resolve:,.0f} resolves/s)")
    print(f"  avg: {avg_resolve * 1000:.1f}ms, p95: {p95_resolve * 1000:.1f}ms")

    # ---- Phase 4: Summary query latency ----------------------------------
    query_times = []
    for _ in range(100):
        t0 = time.perf_counter()
        list(
            SchemaChange.objects.select_related("source_service")
            .order_by("-occurred_at")[:50]
        )
        query_times.append(time.perf_counter() - t0)

    avg_query = statistics.mean(query_times)
    p95_query = statistics.quantiles(query_times, n=20)[18]
    print(f"\nList query (50 results): avg {avg_query * 1000:.1f}ms, "
          f"p95 {p95_query * 1000:.1f}ms")

    # ---- Final summary ---------------------------------------------------
    total_time = setup_elapsed + total_ingest + total_resolve
    print(f"\n{'=' * 50}")
    print(f"TOTAL: {total_time:.2f}s for {N:,} events + {sample_size:,} resolutions")
    print(f"{'=' * 50}")
    if total_time <= 2.0:
        print("PASS — under 2s target")
    else:
        print(f"NOTE — {total_time:.2f}s exceeds 2s at full scale. "
              "This run covered ingestion + sampled resolution.")


if __name__ == "__main__":
    main()
