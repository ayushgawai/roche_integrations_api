"""
tests/conftest.py — pytest fixtures for the Impact Registry test suite.
"""
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "registry.settings")
os.environ["TESTING"] = "1"
django.setup()

import pytest  # noqa: E402
from django.utils import timezone  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402
from registry.models import Service, SchemaChange, ServiceDependency  # noqa: E402


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def producer_service(db):
    return Service.objects.create(
        name="order-service",
        service_type="producer",
        owner_team="Orders",
        contact_email="orders@example.com",
        schema_registry_subject="orders-value",
        endpoints=["http://order-service:8080"],
    )


@pytest.fixture
def consumer_service(db):
    return Service.objects.create(
        name="inventory-service",
        service_type="consumer",
        owner_team="Inventory",
        contact_email="inventory@example.com",
        schema_registry_subject="orders-value",
        endpoints=["http://inventory-service:8081"],
    )


@pytest.fixture
def payment_service(db):
    return Service.objects.create(
        name="payment-service",
        service_type="consumer",
        owner_team="Payments",
        contact_email="payments@example.com",
        schema_registry_subject="orders-value",
        endpoints=["http://payment-service:8082"],
    )


@pytest.fixture
def sample_change(db, producer_service):
    change = SchemaChange.objects.create(
        source_service=producer_service,
        change_type="create_table",
        object_type="table",
        object_name="orders",
        object_schema="public",
        ddl_statement="CREATE TABLE orders (id SERIAL PRIMARY KEY, total NUMERIC);",
        occurred_at=timezone.now(),
        tags=["migration-001"],
    )
    return change


@pytest.fixture
def dependency(db, producer_service, consumer_service):
    return ServiceDependency.objects.create(
        upstream_service=producer_service,
        downstream_service=consumer_service,
        table="orders",
        column="id",
        dependency_type="read",
        is_active=True,
    )
