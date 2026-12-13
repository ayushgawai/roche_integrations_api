"""
registry/models.py — database models.
"""
import uuid
from django.db import models
from django.contrib.postgres.fields import ArrayField


class SchemaChangeQuerySet(models.QuerySet):
    def for_service(self, service_id):
        return self.filter(source_service_id=service_id)

    def since(self, dt):
        return self.filter(occurred_at__gte=dt)


class SchemaChangeManager(models.Manager):
    def create_from_ingest(self, data):
        """Create a SchemaChange from ingest payload."""
        from registry.models import Service
        service = Service.objects.get(id=data["service"])
        return self.create(
            source_service=service,
            change_type=data["change_type"],
            object_type=data.get("object_type", "table"),
            object_name=data["object_name"],
            object_schema=data.get("object_schema", "public"),
            ddl_statement=data.get("ddl_statement", ""),
            before_snapshot=data.get("before_snapshot"),
            after_snapshot=data.get("after_snapshot"),
            migration_version=data.get("migration_version", ""),
            migration_phase="applied",
            tags=data.get("tags", []),
            occurred_at=data["occurred_at"],
        )


class Service(models.Model):
    """
    A downstream or upstream service participating in the schema ecosystem.
    """
    SERVICE_TYPES = (
        ("producer", "Producer"),
        ("consumer", "Consumer"),
        ("orchestrator", "Orchestrator"),
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, unique=True)
    service_type = models.CharField(max_length=20, choices=SERVICE_TYPES)
    owner_team = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    schema_registry_subject = models.CharField(max_length=200, blank=True)
    endpoints = models.JSONField(default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            models.Index(fields=["name"]),
            models.Index(fields=["service_type"]),
        ]

    def __str__(self):
        return self.name


class SchemaChange(models.Model):
    """
    A single schema-change event ingested from producers or migration tools.
    """
    CHANGE_TYPES = (
        ("create_table", "Create Table"),
        ("drop_table", "Drop Table"),
        ("alter_table", "Alter Table"),
        ("create_column", "Create Column"),
        ("drop_column", "Drop Column"),
        ("alter_column", "Alter Column"),
        ("rename_column", "Rename Column"),
        ("create_index", "Create Index"),
        ("drop_index", "Drop Index"),
        ("add_foreign_key", "Add Foreign Key"),
        ("drop_foreign_key", "Drop Foreign Key"),
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="changes"
    )
    change_type = models.CharField(max_length=30, choices=CHANGE_TYPES)
    object_type = models.CharField(max_length=30, default="table")
    object_name = models.CharField(max_length=300)
    object_schema = models.CharField(max_length=200, default="public")
    ddl_statement = models.TextField(blank=True)
    before_snapshot = models.JSONField(null=True, blank=True)
    after_snapshot = models.JSONField(null=True, blank=True)
    migration_version = models.CharField(max_length=50, blank=True)
    migration_phase = models.CharField(max_length=20, default="applied")
    tags = models.JSONField(default=list, blank=True)
    occurred_at = models.DateTimeField()
    ingested_at = models.DateTimeField(auto_now_add=True)

    objects = SchemaChangeManager()
    custom = SchemaChangeQuerySet.as_manager()

    class Meta:
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["source_service", "-occurred_at"]),
            models.Index(fields=["change_type", "-occurred_at"]),
            models.Index(fields=["object_schema", "object_name"]),
        ]

    def __str__(self):
        return f"{self.source_service}.{self.object_name} {self.change_type}"


class ServiceDependency(models.Model):
    """
    Directed edge: upstream_service -> downstream_service on a specific table.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upstream_service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="downstream_deps"
    )
    downstream_service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="upstream_deps"
    )
    table = models.CharField(max_length=200)
    column = models.CharField(max_length=200, blank=True)
    dependency_type = models.CharField(
        max_length=20, choices=(("read", "Read"), ("write", "Write"))
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [
            "upstream_service", "downstream_service", "table", "column"
        ]
        indexes = [
            models.Index(fields=["upstream_service", "table"]),
            models.Index(fields=["downstream_service", "table"]),
        ]

    def __str__(self):
        return f"{self.upstream_service} -> {self.downstream_service}.{self.table}"


class ImpactAnalysis(models.Model):
    """
    Pre-computed dependency blast-radius for a schema change.
    """
    SEVERITY = (
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    schema_change = models.ForeignKey(
        SchemaChange, on_delete=models.CASCADE, related_name="impacts"
    )
    impacted_service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="impacts"
    )
    impact_type = models.CharField(max_length=50)  # breaking, backward-compat, advisory
    severity = models.CharField(max_length=10, choices=SEVERITY, default="medium")
    details = models.JSONField(default=dict, blank=True)
    computed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["schema_change", "impacted_service"]
        ordering = ["-severity", "-computed_at"]
        indexes = [
            models.Index(fields=["schema_change", "severity"]),
            models.Index(fields=["impacted_service", "-computed_at"]),
        ]

    def __str__(self):
        return f"{self.schema_change} -> {self.impacted_service} ({self.severity})"


class WebhookSubscription(models.Model):
    """
    URL endpoint to notify when changes impact a specific service.
    """
    EVENTS = (
        ("schema_change", "Schema Change"),
        ("breaking_change", "Breaking Change"),
        ("dependency_shift", "Dependency Shift"),
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    service = models.ForeignKey(
        Service, on_delete=models.CASCADE, related_name="webhooks"
    )
    target_url = models.URLField()
    secret = models.CharField(max_length=200, blank=True)
    event_types = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    headers = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.service.name} -> {self.target_url}"


class WebhookDelivery(models.Model):
    """
    Single delivery attempt for a webhook subscription.
    """
    STATUS = (
        ("pending", "Pending"),
        ("sent", "Sent"),
        ("failed", "Failed"),
        ("retrying", "Retrying"),
    )
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subscription = models.ForeignKey(
        WebhookSubscription, on_delete=models.CASCADE, related_name="deliveries"
    )
    event = models.CharField(max_length=50)
    payload = models.JSONField()
    status = models.CharField(max_length=10, choices=STATUS, default="pending")
    http_status = models.IntegerField(null=True, blank=True)
    response_body = models.TextField(blank=True)
    attempt = models.IntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["subscription", "status"]),
            models.Index(fields=["status", "next_retry_at"]),
        ]

    def __str__(self):
        return f"{self.subscription.target_url} [{self.status}]"
