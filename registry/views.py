"""
registry/views.py — DRF views / viewsets.
"""
import datetime
import uuid

from django.utils import timezone
from rest_framework import status, viewsets, mixins
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticatedOrReadOnly

from registry.models import (
    Service,
    SchemaChange,
    ServiceDependency,
    ImpactAnalysis,
    WebhookSubscription,
    WebhookDelivery,
)
from registry.serializers import (
    ServiceSerializer,
    SchemaChangeSerializer,
    SchemaChangeIngestSerializer,
    ServiceDependencySerializer,
    ImpactAnalysisSerializer,
    ImpactAnalysisRequestSerializer,
    ImpactNodeSerializer,
    WebhookSubscriptionSerializer,
    WebhookDeliverySerializer,
)
from registry.services import DependencyGraphService


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------
class ServiceViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """CRUD for services."""
    queryset = Service.objects.all()
    serializer_class = ServiceSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"

    @action(detail=True, methods=["get"])
    def dependencies(self, request, id=None):
        service = self.get_object()
        direction = request.query_params.get("direction", "upstream")
        qs = ServiceDependency.objects.filter(
            upstream_service=service if direction == "downstream" else service,
            downstream_service=service if direction == "upstream" else service,
            is_active=True,
        ).select_related("upstream_service", "downstream_service")
        serializer = ServiceDependencySerializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def impacts(self, request, id=None):
        service = self.get_object()
        impacts = ImpactAnalysis.objects.filter(
            impacted_service=service
        ).select_related("schema_change").order_by("-computed_at")[:100]
        serializer = ImpactAnalysisSerializer(impacts, many=True)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# SchemaChange
# ---------------------------------------------------------------------------
class SchemaChangeViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """Ingest and query schema-change events."""
    queryset = SchemaChange.objects.select_related("source_service").all()
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"

    def get_serializer_class(self):
        if self.action == "ingest":
            return SchemaChangeIngestSerializer
        return SchemaChangeSerializer

    def create(self, request, *args, **kwargs):
        serializer = SchemaChangeIngestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        change = SchemaChange.objects.create_from_ingest(serializer.validated_data)
        out = SchemaChangeSerializer(change)
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["post"], url_path="ingest")
    def ingest(self, request):
        serializer = SchemaChangeIngestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        change = SchemaChange.objects.create_from_ingest(serializer.validated_data)
        out = SchemaChangeSerializer(change)
        return Response(out.data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def stats(self, request):
        qs = SchemaChange.objects.all()
        result = {
            "total": qs.count(),
            "by_type": dict(
                qs.values_list("change_type")
                .annotate(c=models.Count("change_type"))
                .values_list("change_type", "c")
            ),
        }
        return Response(result)


# ---------------------------------------------------------------------------
# ImpactAnalysis
# ---------------------------------------------------------------------------
class ImpactAnalysisViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Query pre-computed impact analyses and trigger new ones."""
    queryset = (
        ImpactAnalysis.objects.select_related("schema_change", "impacted_service")
        .all()
    )
    serializer_class = ImpactAnalysisSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"

    @action(detail=False, methods=["post"])
    def analyze(self, request):
        serializer = ImpactAnalysisRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        change_id = data.get("change_id")
        service_id = data.get("service_id")
        table = data.get("table")
        depth = data.get("depth", 3)

        if not change_id and not service_id and not table:
            return Response(
                {"detail": "Provide change_id, service_id, or table."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            change = SchemaChange.objects.get(id=change_id) if change_id else None
        except SchemaChange.DoesNotExist:
            return Response(
                {"detail": f"SchemaChange {change_id} not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        service = None
        if service_id:
            try:
                service = Service.objects.get(id=service_id)
            except Service.DoesNotExist:
                return Response(
                    {"detail": f"Service {service_id} not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

        graph = DependencyGraphService()
        nodes = graph.compute_impact(change, service, table, depth)

        return Response(ImpactNodeSerializer(nodes, many=True).data)


# ---------------------------------------------------------------------------
# WebhookSubscription
# ---------------------------------------------------------------------------
class WebhookSubscriptionViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Manage webhook subscriptions."""
    queryset = WebhookSubscription.objects.select_related("service").all()
    serializer_class = WebhookSubscriptionSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"


# ---------------------------------------------------------------------------
# ChangeFeed — read-only changelog
# ---------------------------------------------------------------------------
class ChangeFeedViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Read-only change feed with optional filtering."""
    queryset = SchemaChange.objects.select_related("source_service").all()
    serializer_class = SchemaChangeSerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"

    def get_queryset(self):
        qs = super().get_queryset()
        service = self.request.query_params.get("service")
        change_type = self.request.query_params.get("change_type")
        since = self.request.query_params.get("since")
        if service:
            qs = qs.filter(source_service__name=service)
        if change_type:
            qs = qs.filter(change_type=change_type)
        if since:
            try:
                dt = datetime.datetime.fromisoformat(since)
                qs = qs.filter(occurred_at__gte=dt)
            except (ValueError, TypeError):
                pass
        return qs


# ---------------------------------------------------------------------------
# WebhookDelivery — read-only
# ---------------------------------------------------------------------------
class WebhookDeliveryViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    queryset = WebhookDelivery.objects.select_related("subscription").all()
    serializer_class = WebhookDeliverySerializer
    permission_classes = [IsAuthenticatedOrReadOnly]
    lookup_field = "id"
