"""
tests/test_webhook.py — Webhook dispatcher tests.
"""
from unittest.mock import MagicMock, patch
import json

import pytest
from django.utils import timezone

from registry.models import Service, WebhookSubscription, SchemaChange, ImpactAnalysis
from registry.services.webhook_dispatcher import WebhookDispatcher


@pytest.mark.django_db
class TestWebhookDispatcher:
    def setup_method(self):
        self.dispatch = WebhookDispatcher(timeout=5, max_retries=2)

    def test_build_payload(self, consumer_service):
        sub = WebhookSubscription(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["breaking_change"],
            is_active=True,
        )
        payload = self.dispatch._build_payload(sub, "breaking_change", {"table": "orders"})
        assert payload["event"] == "breaking_change"
        assert payload["service"] == "inventory-service"

    def test_sign_payload(self):
        sig = self.dispatch._sign_payload({"a": 1}, "secret123")
        assert isinstance(sig, str)
        assert len(sig) == 64  # SHA256 hex

    @patch("registry.services.webhook_dispatcher.httpx.Client")
    def test_deliver_success(self, mock_client_cls, consumer_service):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "ok"
        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_cls.return_value = mock_client

        sub = WebhookSubscription.objects.create(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["schema_change"],
        )
        delivery = self.dispatch.deliver(sub, "schema_change", {"hello": "world"})
        assert delivery.status == "sent"
        assert delivery.http_status == 200

    @patch("registry.services.webhook_dispatcher.httpx.Client")
    def test_deliver_failure_triggers_retry(self, mock_client_cls, consumer_service):
        mock_client = MagicMock()
        mock_client.post.side_effect = Exception("connection refused")
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_cls.return_value = mock_client

        sub = WebhookSubscription.objects.create(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["schema_change"],
        )
        delivery = self.dispatch.deliver(sub, "schema_change", {"hello": "world"})
        assert delivery.status == "retrying"
        assert delivery.attempt == 2

    @patch("registry.services.webhook_dispatcher.httpx.Client")
    def test_process_retries(self, mock_client_cls, consumer_service):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "ok"
        mock_client = MagicMock()
        mock_client.post.return_value = mock_response
        mock_client.__enter__ = MagicMock(return_value=mock_client)
        mock_client.__exit__ = MagicMock(return_value=False)
        mock_client_cls.return_value = mock_client

        sub = WebhookSubscription.objects.create(
            service=consumer_service,
            target_url="https://example.com/hook",
            event_types=["schema_change"],
        )
        delivery = WebhookDelivery.objects.create(
            subscription=sub,
            event="schema_change",
            payload={"a": 1},
            status="retrying",
            attempt=1,
            next_retry_at=timezone.now(),
        )
        count = self.dispatch.process_retries()
        assert count == 1
        delivery.refresh_from_db()
        assert delivery.status == "sent"
