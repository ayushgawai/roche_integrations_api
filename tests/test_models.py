"""
tests/test_models.py — Unit tests for the core models.
"""
import pytest
from django.utils import timezone
from registry.models import (
    Service,
    SchemaChange,
    ServiceDependency,
    ImpactAnalysis,
    WebhookSubscription,
)


@pytest.mark.django_db
class TestService:
    def test_create_service(self):
        svc = Service.objects.create(
            name="analytics-service",
            service_type="consumer",
            owner_team="Data",
        )
        assert svc.id is not None
        assert str(svc) == "analytics-service"

    def test_unique_name(self):
        Service.objects.create(name="svc", service_type="producer")
        with pytest.raises(Exception):
            Service.objects.create(name="svc", service_type="consumer")


@pytest.mark.django_db
class TestSchemaChange:
    def test_create_change(self, producer_service):
        change = SchemaChange.objects.create(
            source_service=producer_service,
            change_type="add_column",
            object_name="orders",
            ddl_statement="ALTER TABLE orders ADD COLUMN notes TEXT;",
            occurred_at=timezone.now(),
        )
        assert change.change_type == "add_column"
        assert change.ingested_at is not None

    def test_create_from_ingest(self, producer_service):
        data = {
            "service": str(producer_service.id),
            "change_type": "create_index",
            "object_name": "orders",
            "ddl_statement": "CREATE INDEX idx_orders_id ON orders (id);",
            "occurred_at": timezone.now().isoformat(),
        }
        change = SchemaChange.objects.create_from_ingest(data)
        assert change.source_service == producer_service
        assert change.object_name == "orders"

    def test_tags_default(self, producer_service):
        change = SchemaChange.objects.create(
            source_service=producer_service,
            change_type="create_table",
            object_name="t",
            occurred_at=timezone.now(),
        )
        assert change.tags == []


@pytest.mark.django_db
class TestServiceDependency:
    def test_create_dependency(self, producer_service, consumer_service):
        dep = ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            dependency_type="read",
        )
        assert str(dep) == (
            f"{producer_service.name} -> {consumer_service.name}.orders"
        )

    def test_unique_constraint(self, producer_service, consumer_service):
        ServiceDependency.objects.create(
            upstream_service=producer_service,
            downstream_service=consumer_service,
            table="orders",
            column="id",
            dependency_type="read",
        )
        with pytest.raises(Exception):
            ServiceDependency.objects.create(
                upstream_service=producer_service,
                downstream_service=consumer_service,
                table="orders",
                column="id",
                dependency_type="write",
            )


@pytest.mark.django_db
class TestImpactAnalysis:
    def test_create_impact(self, sample_change, consumer_service):
        impact = ImpactAnalysis.objects.create(
            schema_change=sample_change,
            impacted_service=consumer_service,
            impact_type="breaking",
            severity="high",
            details={"table": "orders"},
        )
        assert impact.severity == "high"
        assert "schema_change" in impact.__str__()


@pytest.mark.django_db
class TestWebhook:
    def test_create_webhook(self, consumer_service):
        sub = WebhookSubscription.objects.create(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["schema_change", "breaking_change"],
            is_active=True,
        )
        assert sub.is_active
        assert "example.com" in str(sub)
