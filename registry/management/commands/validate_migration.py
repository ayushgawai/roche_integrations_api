"""
registry/management/commands/validate_migration.py — CLI to validate schema migrations.
"""
import sys
from datetime import datetime, timezone

from django.core.management.base import BaseCommand
from django.utils import timezone as dj_timezone
from registry.models import Service, SchemaChange, ServiceDependency, ImpactAnalysis
from registry.services.dependency_graph import DependencyGraphService


class Command(BaseCommand):
    help = (
        "Simulate a migration by ingesting schema-change events, "
        "computing impact analysis, and reporting breaking changes."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--service",
            help="Filter to changes from a specific service name.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Analyze without persisting changes.",
        )
        parser.add_argument(
            "--output",
            choices=["text", "json"],
            default="text",
            help="Output format.",
        )
        parser.add_argument(
            "--change-id",
            help="Analyse a specific change by UUID.",
        )
        parser.add_argument(
            "--depth",
            type=int,
            default=3,
            help="Max dependency graph traversal depth.",
        )

    def handle(self, *args, **options):
        output = options["output"]
        if options["change_id"]:
            try:
                change = SchemaChange.objects.get(id=options["change_id"])
            except SchemaChange.DoesNotExist:
                self.stderr.write(f"Change {options['change_id']} not found.")
                sys.exit(1)
            changes = [change]
        else:
            qs = SchemaChange.objects.select_related("source_service")
            if options["service"]:
                qs = qs.filter(source_service__name=options["service"])
            changes = list(qs.order_by("-occurred_at")[:500])

        graph = DependencyGraphService()
        report = []
        breaking_count = 0
        total_impacted = 0

        for change in changes:
            depth_val = options["depth"]
            nodes = graph.compute_impact(change, depth=depth_val)
            breaking = [n for n in nodes if n.impact_type == "breaking"]
            breaking_count += len(breaking)
            total_impacted += len(nodes)
            if not options["dry_run"] and nodes:
                graph.persist_impacts(change, nodes)
            report.append({
                "change_id": str(change.id),
                "service": change.source_service.name,
                "change_type": change.change_type,
                "object": f"{change.object_schema}.{change.object_name}",
                "impacts": len(nodes),
                "breaking": len(breaking),
            })

        if output == "json":
            import json
            self.stdout.write(json.dumps({
                "changes_analysed": len(changes),
                "total_impacts": total_impacted,
                "breaking_changes": breaking_count,
                "details": report,
            }, indent=2))
        else:
            self.stdout.write(
                f"\nMigration Validation Report — {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )
            self.stdout.write("=" * 70)
            self.stdout.write(f"Changes analysed  : {len(changes)}")
            self.stdout.write(f"Total impacts     : {total_impacted}")
            self.stdout.write(f"Breaking changes  : {breaking_count}")
            self.stdout.write("-" * 70)
            for r in report:
                self.stdout.write(
                    f"  [{r['change_type']:20s}] {r['service']:20s} {r['object']}"
                    f"  impacts={r['impacts']}  breaking={r['breaking']}"
                )
            self.stdout.write("=" * 70)
            if breaking_count > 0:
                self.stdout.write(
                    self.style.WARNING(
                        f"\n{breaking_count} breaking impact(s) detected. "
                        "Review before promoting to production."
                    )
                )
            else:
                self.stdout.write(self.style.SUCCESS("\nNo breaking changes detected."))
