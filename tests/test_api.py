"""
tests/test_api.py — API integration tests.
"""
import pytest
from django.utils import timezone

from registry.models import Service, SchemaChange


@pytest.mark.django_db
class TestSchemaChangeEndpoints:
    def test_list_changes(self, api_client, sample_change):
        resp = api_client.get("/api/changes/")
        assert resp.status_code == 200
        assert resp.data["count"] >= 1

    def test_retrieve_change(self, api_client, sample_change):
        resp = api_client.get(f"/api/changes/{sample_change.id}/")
        assert resp.status_code == 200
        assert resp.data["object_name"] == "orders"

    def test_create_change_via_api(self, api_client, producer_service):
        payload = {
            "service": str(producer_service.id),
            "change_type": "create_table",
            "object_name": "new_table",
            "ddl_statement": "CREATE TABLE new_table (id SERIAL);",
            "occurred_at": timezone.now().isoformat(),
        }
        resp = api_client.post("/api/changes/", payload, format="json")
        assert resp.status_code == 201
        assert resp.data["object_name"] == "new_table"

    def test_ingest_endpoint(self, api_client, producer_service):
        payload = {
            "service": str(producer_service.id),
            "change_type": "drop_table",
            "object_name": "old_table",
            "ddl_statement": "DROP TABLE old_table;",
            "occurred_at": timezone.now().isoformat(),
        }
        resp = api_client.post("/api/changes/ingest/", payload, format="json")
        assert resp.status_code == 201

    def test_stats_endpoint(self, api_client, sample_change):
        resp = api_client.get("/api/changes/stats/")
        assert resp.status_code == 200
        assert "total" in resp.data

    def test_filter_changes_by_service(self, api_client, producer_service, consumer_service):
        for _ in range(3):
            SchemaChange.objects.create(
                source_service=producer_service,
                change_type="create_column",
                object_name="orders",
                occurred_at=timezone.now(),
            )
        resp = api_client.get(f"/api/changes/?service={producer_service.name}")
        assert resp.status_code == 200
        assert resp.data["count"] >= 3


@pytest.mark.django_db
class TestServiceEndpoints:
    def test_list_services(self, api_client, producer_service, consumer_service):
        resp = api_client.get("/api/services/")
        assert resp.status_code == 200
        names = [s["name"] for s in resp.data["results"]]
        assert "order-service" in names

    def test_retrieve_service(self, api_client, producer_service):
        resp = api_client.get(f"/api/services/{producer_service.id}/")
        assert resp.status_code == 200
        assert resp.data["name"] == "order-service"


@pytest.mark.django_db
class TestImpactEndpoints:
    def test_impact_analysis_by_service(self, api_client, dependency):
        resp = api_client.post(
            "/api/impacts/analyze/",
            {"service_id": str(dependency.downstream_service.id)},
            format="json",
        )
        assert resp.status_code == 200
        assert isinstance(resp.data, list)

    def test_impact_analysis_by_table(self, api_client):
        resp = api_client.post(
            "/api/impacts/analyze/",
            {"table": "orders"},
            format="json",
        )
        assert resp.status_code == 200


@pytest.mark.django_db
class TestWebhookEndpoints:
    def test_create_subscription(self, api_client, consumer_service):
        payload = {
            "service": str(consumer_service.id),
            "target_url": "https://example.com/hook",
            "event_types": ["schema_change"],
            "is_active": True,
        }
        resp = api_client.post("/api/webhooks/", payload, format="json")
        assert resp.status_code == 201
        assert resp.data["target_url"] == "https://example.com/hook"

    def test_list_subscriptions(self, api_client, consumer_service):
        from registry.models import WebhookSubscription
        WebhookSubscription.objects.create(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["breaking_change"],
        )
        resp = api_client.get("/api/webhooks/")
        assert resp.status_code == 200


@pytest.mark.django_db
class TestChangeFeedEndpoints:
    def test_feed_with_since(self, api_client, sample_change):
        since = sample_change.occurred_at.isoformat()
        resp = api_client.get(f"/api/feed/?since={since}")
        assert resp.status_code == 200
        assert resp.data["count"] >= 1
