"""
registry/admin.py — Django admin registrations.
"""
from django.contrib import admin

from registry.models import (
    Service,
    SchemaChange,
    ServiceDependency,
    ImpactAnalysis,
    WebhookSubscription,
    WebhookDelivery,
)


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ["name", "service_type", "owner_team", "created_at"]
    search_fields = ["name", "owner_team", "contact_email"]
    list_filter = ["service_type"]


@admin.register(SchemaChange)
class SchemaChangeAdmin(admin.ModelAdmin):
    list_display = [
        "id", "source_service", "change_type", "object_name",
        "object_schema", "occurred_at", "ingested_at",
    ]
    list_filter = ["change_type", "source_service", "migration_phase"]
    search_fields = ["object_name", "object_schema", "migration_version"]
    date_hierarchy = "occurred_at"


@admin.register(ServiceDependency)
class ServiceDependencyAdmin(admin.ModelAdmin):
    list_display = [
        "upstream_service", "downstream_service", "table", "column", "dependency_type"
    ]
    list_filter = ["dependency_type", "is_active"]
    search_fields = ["table", "column"]


@admin.register(ImpactAnalysis)
class ImpactAnalysisAdmin(admin.ModelAdmin):
    list_display = [
        "schema_change", "impacted_service", "impact_type", "severity", "computed_at"
    ]
    list_filter = ["severity", "impact_type"]
    search_fields = ["impacted_service__name"]


@admin.register(WebhookSubscription)
class WebhookSubscriptionAdmin(admin.ModelAdmin):
    list_display = ["service", "target_url", "is_active", "created_at"]
    list_filter = ["is_active"]
    search_fields = ["target_url", "service__name"]


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ["subscription", "event", "status", "http_status", "attempt", "created_at"]
    list_filter = ["status", "attempt"]
    search_fields = ["subscription__target_url"]
