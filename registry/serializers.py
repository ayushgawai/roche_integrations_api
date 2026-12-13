"""
registry/serializers.py — DRF serializers.
"""
from rest_framework import serializers
from registry.models import (
    Service,
    SchemaChange,
    ServiceDependency,
    ImpactAnalysis,
    WebhookSubscription,
    WebhookDelivery,
)


class ServiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = "__all__"


class ServiceNestedSerializer(serializers.ModelSerializer):
    class Meta:
        model = Service
        fields = ["id", "name", "service_type", "owner_team"]


class SchemaChangeSerializer(serializers.ModelSerializer):
    source_service_name = serializers.CharField(
        source="source_service.name", read_only=True
    )
    service = serializers.UUIDField(
        source="source_service.id", write_only=True
    )

    class Meta:
        model = SchemaChange
        fields = [
            "id",
            "source_service",
            "source_service_name",
            "service",
            "change_type",
            "object_type",
            "object_name",
            "object_schema",
            "ddl_statement",
            "before_snapshot",
            "after_snapshot",
            "migration_version",
            "migration_phase",
            "tags",
            "occurred_at",
            "ingested_at",
        ]
        read_only_fields = ["ingested_at", "source_service"]


class SchemaChangeIngestSerializer(serializers.Serializer):
    """Lightweight ingest serializer — avoids returning full objects."""
    service = serializers.UUIDField()
    change_type = serializers.CharField()
    object_type = serializers.CharField(default="table")
    object_name = serializers.CharField()
    object_schema = serializers.CharField(default="public")
    ddl_statement = serializers.CharField(required=False, allow_blank=True)
    before_snapshot = serializers.JSONField(required=False, allow_null=True)
    after_snapshot = serializers.JSONField(required=False, allow_null=True)
    migration_version = serializers.CharField(required=False, allow_blank=True)
    tags = serializers.ListField(
        child=serializers.CharField(), default=list, required=False
    )
    occurred_at = serializers.DateTimeField()

    def validate(self, data):
        if not data.get("ddl_statement") and not data.get("before_snapshot"):
            raise serializers.ValidationError(
                "Either ddl_statement or before_snapshot is required."
            )
        return data


class ServiceDependencySerializer(serializers.ModelSerializer):
    upstream_service_name = ServiceNestedSerializer(source="upstream_service")
    downstream_service_name = ServiceNestedSerializer(source="downstream_service")

    class Meta:
        model = ServiceDependency
        fields = "__all__"


class ImpactAnalysisSerializer(serializers.ModelSerializer):
    service = ServiceNestedSerializer(source="impacted_service")
    change = serializers.StringRelatedField(source="schema_change")

    class Meta:
        model = ImpactAnalysis
        fields = "__all__"


class WebhookSubscriptionSerializer(serializers.ModelSerializer):
    service_name = serializers.CharField(source="service.name", read_only=True)

    class Meta:
        model = WebhookSubscription
        fields = "__all__"


class WebhookDeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookDelivery
        fields = "__all__"


class ImpactAnalysisRequestSerializer(serializers.Serializer):
    """Request body for the impact-analysis endpoint."""
    change_id = serializers.UUIDField(required=False)
    service_id = serializers.UUIDField(required=False)
    table = serializers.CharField(required=False, allow_blank=True)
    depth = serializers.IntegerField(required=False, default=3, min_value=1, max_value=10)


class ImpactNodeSerializer(serializers.Serializer):
    """Tree node for dependency graph results."""
    service = ServiceNestedSerializer()
    table = serializers.CharField()
    depth = serializers.IntegerField()
    impact_type = serializers.CharField()
    children = serializers.ListField(child=lambda: None, required=False)
