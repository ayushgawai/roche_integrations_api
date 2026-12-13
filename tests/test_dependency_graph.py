"""
tests/test_dependency_graph.py — Dependency graph tests.
"""
import pytest
from django.utils import timezone

from registry.models import Service, SchemaChange, ServiceDependency
from registry.services.dependency_graph import DependencyGraphService


@pytest.mark.django_db
class TestDependencyGraph:
    def test_get_dependency_graph_empty(self):
        svc = DependencyGraphService()
        graph = svc.get_dependency_graph()
        assert graph == {}

    def test_get_dependency_graph(self, producer_service, consumer_service, payment_service):
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            dependency_type="read",
        )
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=payment_service,
            table="orders",
            dependency_type="write",
        )
        svc = DependencyGraphService()
        graph = svc.get_dependency_graph()
        assert consumer_service.id in graph.get(producer_service.id, set())
        assert payment_service.id in graph.get(producer_service.id, set())

    def test_compute_impact_direct(self, producer_service, consumer_service):
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            dependency_type="read",
        )
        change = SchemaChange.objects.create(
            source_service=producer_service,
            change_type="drop_column",
            object_name="orders",
            occurred_at=timezone.now(),
        )
        svc = DependencyGraphService()
        nodes = svc.compute_impact(change)
        services_impacted = [n.service.id for n in nodes]
        assert consumer_service.id in services_impacted

    def test_compute_impact_breaking_severity(self, producer_service, consumer_service):
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            dependency_type="read",
        )
        change = SchemaChange.objects.create(
            source_service=producer_service,
            change_type="drop_table",
            object_name="orders",
            occurred_at=timezone.now(),
        )
        svc = DependencyGraphService()
        nodes = svc.compute_impact(change)
        assert nodes[0].severity == "critical"
        assert nodes[0].impact_type == "breaking"

    def test_compute_impact_depth_limit(self, producer_service, consumer_service, payment_service):
        ServiceDependency.objects.create(
            upstream_service=consumer_service,
            downstream_service=payment_service,
            table="orders",
            dependency_type="read",
        )
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            dependency_type="read",
        )
        change = SchemaChange.objects.create(
            source_service=producer_service,
            change_type="drop_table",
            object_name="orders",
            occurred_at=timezone.now(),
        )
        svc = DependencyGraphService()
        nodes_d1 = svc.compute_impact(change, max_depth=1)
        nodes_d2 = svc.compute_impact(change, max_depth=2)
        assert len(nodes_d1) <= len(nodes_d2)
        assert len(nodes_d2) >= 1

    def test_persist_impacts(self, sample_change, consumer_service, producer_service):
        svc = DependencyGraphService()
        from registry.services.dependency_graph import ImpactNode
        node = ImpactNode(
            service=consumer_service,
            table="orders",
            depth=1,
            impact_type="breaking",
            severity="high",
        )
        results = svc.persist_impacts(sample_change, [node])
        assert len(results) == 1
        assert ImpactAnalysis.objects.filter(
            schema_change=sample_change, impacted_service=consumer_service
        ).exists()
