"""
registry/urls_api.py — API URL configuration.
"""
from django.urls import path
from rest_framework.routers import DefaultRouter
from registry.views import (
    SchemaChangeViewSet,
    ServiceViewSet,
    ImpactAnalysisViewSet,
    WebhookSubscriptionViewSet,
    ChangeFeedViewSet,
)

router = DefaultRouter()
router.register(r"changes", SchemaChangeViewSet, basename="schema-change")
router.register(r"services", ServiceViewSet, basename="service")
router.register(r"impacts", ImpactAnalysisViewSet, basename="impact")
router.register(r"webhooks", WebhookSubscriptionViewSet, basename="webhook")
router.register(r"feed", ChangeFeedViewSet, basename="change-feed")

urlpatterns = router.urls
