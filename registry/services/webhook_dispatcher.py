"""
registry/services/webhook_dispatcher.py — Webhook delivery with retries.
"""
import datetime
import hashlib
import hmac
import json
import logging
import time
from typing import Any

import httpx

from django.conf import settings as dj_settings
from django.utils import timezone
from registry.models import WebhookSubscription, WebhookDelivery, ImpactAnalysis, SchemaChange
from registry.serializers import ImpactAnalysisSerializer

logger = logging.getLogger(__name__)


class WebhookDispatcher:
    """Sign payloads, POST to targets, record deliveries."""

    def __init__(self, timeout: int | None = None, max_retries: int | None = None):
        self.timeout = timeout or getattr(dj_settings, "WEBHOOK_TIMEOUT", 10)
        self.max_retries = max_retries or getattr(dj_settings, "WEBHOOK_MAX_RETRIES", 3)
        self.retry_delay = getattr(dj_settings, "WEBHOOK_RETRY_DELAY", 60)

    def _sign_payload(self, payload: dict, secret: str) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str).encode()
        return hmac.new(
            secret.encode(), raw, hashlib.sha256
        ).hexdigest()

    def _build_payload(
        self, subscription: WebhookSubscription, event: str, data: Any
    ) -> dict:
        return {
            "event": event,
            "subscription_id": str(subscription.id),
            "service": subscription.service.name,
            "timestamp": time.time(),
            "data": data,
        }

    def deliver(self, subscription: WebhookSubscription, event: str, data: Any) -> WebhookDelivery:
        payload = self._build_payload(subscription, event, data)
        headers = dict(subscription.headers or {})
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("User-Agent", "Impact-Registry-Webhook/0.1")
        if subscription.secret:
            headers["X-Impact-Signature"] = self._sign_payload(
                payload, subscription.secret
            )

        delivery = WebhookDelivery.objects.create(
            subscription=subscription,
            event=event,
            payload=payload,
            attempt=1,
        )
        self._send(delivery, payload, headers)
        return delivery

    def _send(self, delivery: WebhookDelivery, payload: dict, headers: dict):
        url = delivery.subscription.target_url
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
            delivery.http_status = resp.status_code
            delivery.response_body = resp.text[:4000]
            if resp.status_code < 400:
                delivery.status = "sent"
                delivery.delivered_at = timezone.now()
                logger.info("Webhook delivered to %s (%d)", url, resp.status_code)
            else:
                delivery.status = "failed"
                logger.warning("Webhook rejected by %s (%d)", url, resp.status_code)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            delivery.status = "failed"
            delivery.response_body = str(exc)
            logger.warning("Webhook to %s failed: %s", url, exc)
            self._maybe_retry(delivery)
        delivery.save()

    def _maybe_retry(self, delivery: WebhookDelivery):
        if delivery.attempt < self.max_retries:
            delivery.status = "retrying"
            delivery.attempt += 1
            delivery.next_retry_at = timezone.now() + datetime.timedelta(
                seconds=self.retry_delay * delivery.attempt
            )
            delivery.save(update_fields=["status", "attempt", "next_retry_at"])
            logger.info(
                "Scheduling retry %d for %s", delivery.attempt, delivery.subscription.target_url
            )

    def process_retries(self):
        pending = WebhookDelivery.objects.filter(
            status="retrying", next_retry_at__lte=timezone.now()
        ).select_related("subscription")
        count = 0
        for delivery in pending:
            headers = dict(delivery.subscription.headers or {})
            headers.setdefault("Content-Type", "application/json")
            if delivery.subscription.secret:
                headers["X-Impact-Signature"] = self._sign_payload(
                    delivery.payload, delivery.subscription.secret
                )
            self._send(delivery, delivery.payload, headers)
            count += 1
        return count

    def dispatch_impacts(self, change: SchemaChange):
        """Find impacted services and fire webhooks for each active subscription."""
        impacts = ImpactAnalysis.objects.filter(
            schema_change=change
        ).select_related("impacted_service")
        for impact in impacts:
            subs = WebhookSubscription.objects.filter(
                service=impact.impacted_service, is_active=True
            )
            event = "breaking_change" if impact.impact_type == "breaking" else "schema_change"
            for sub in subs:
                self.deliver(sub, event, ImpactAnalysisSerializer(impact).data)
