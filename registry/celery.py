"""
registry/celery.py — Celery app configuration.
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "registry.settings")

app = Celery("registry")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@app.on_after_finalize.connect
def setup_periodic_tasks(sender, **kwargs):
    sender.add_periodic_task(120.0, process_webhook_retries.s(), name="webhook-retries")


@app.task
def process_webhook_retries():
    from registry.services.webhook_dispatcher import WebhookDispatcher
    count = WebhookDispatcher().process_retries()
    return {"processed": count}
