"""
registry/services/dependency_graph.py — Dependency graph and impact analysis.
"""
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from registry.models import Service, SchemaChange, ServiceDependency, ImpactAnalysis

logger = logging.getLogger(__name__)

BREAKING_TYPES = {
    "drop_table", "drop_column", "alter_column",
    "rename_column", "drop_index", "drop_foreign_key",
}
ADVISORY_TYPES = {"create_column", "create_index", "add_foreign_key"}


@dataclass
class ImpactNode:
    service: Service
    table: str
    depth: int
    impact_type: str
    severity: str
    children: list["ImpactNode"] = field(default_factory=list)


class DependencyGraphService:
    """
    Build a directed graph of service dependencies and compute blast radius.
    """

    def get_dependency_graph(self) -> dict[int, set]:
        """Return adjacency list: {service_id: {downstream_service_ids}}."""
        deps = ServiceDependency.objects.filter(
            is_active=True
        ).values_list("upstream_service_id", "downstream_service_id")
        graph: dict[int, set] = {}
        for upstream, downstream in deps:
            graph.setdefault(upstream, set()).add(downstream)
            graph.setdefault(downstream, set()).add(upstream)
        return graph

    def get_table_dependencies(self, table: str) -> list[ServiceDependency]:
        return list(
            ServiceDependency.objects.filter(table=table, is_active=True).select_related(
                "upstream_service", "downstream_service"
            )
        )

    def compute_impact(
        self,
        change: SchemaChange | None,
        service: Service | None = None,
        table: str = "",
        max_depth: int = 3,
    ) -> list[ImpactNode]:
        """
        Compute which services are impacted by a schema change.

        If a change is given, derive the table and dependency direction from it.
        If a table is given directly, search all deps touching that table.
        """
        if change:
            t = change.object_name
            ctype = change.change_type
            direction = (
                "upstream" if ctype in BREAKING_TYPES else "downstream"
            )
        else:
            t = table
            direction = "both"
            ctype = "unknown"

        nodes: list[ImpactNode] = []
        visited = set()
        queue: deque[tuple[Service, int]] = deque()

        if service:
            queue.append((service, 0))
        else:
            deps = self.get_table_dependencies(t)
            services_seen = set()
            for dep in deps:
                for svc in (dep.upstream_service, dep.downstream_service):
                    if svc.id not in services_seen:
                        services_seen.add(svc.id)
                        queue.append((svc, 0))

        while queue:
            current, depth = queue.popleft()
            if current.id in visited or depth > max_depth:
                continue
            visited.add(current.id)
            if depth > 0:
                impact_type = "breaking" if ctype in BREAKING_TYPES else "advisory"
                severity = "critical" if ctype in {"drop_table", "drop_column"} else (
                    "high" if ctype in BREAKING_TYPES else "medium"
                )
                nodes.append(
                    ImpactNode(
                        service=current,
                        table=t,
                        depth=depth,
                        impact_type=impact_type,
                        severity=severity,
                    )
                )
            graph = self.get_dependency_graph()
            neighbors = graph.get(current.id, set())
            for nid in neighbors:
                if nid not in visited:
                    try:
                        neighbor = Service.objects.get(id=nid)
                        queue.append((neighbor, depth + 1))
                    except Service.DoesNotExist:
                        continue

        return nodes

    def persist_impacts(
        self, change: SchemaChange, nodes: list[ImpactNode]
    ) -> list[ImpactAnalysis]:
        results = []
        for node in nodes:
            obj, _ = ImpactAnalysis.objects.update_or_create(
                schema_change=change,
                impacted_service=node.service,
                defaults={
                    "impact_type": node.impact_type,
                    "severity": node.severity,
                    "details": {
                        "table": node.table,
                        "depth": node.depth,
                    },
                },
            )
            results.append(obj)
        return results
