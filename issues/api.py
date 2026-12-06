"""HTTP API for the same actions as the pages."""

from django.db import transaction
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from issues.models import Issue, Suggestion
from issues.permissions import IsStaffUser
from issues.serializers import (
    AuditLogSerializer,
    IssueSerializer,
    IssueUpdateSerializer,
    SuggestionSerializer,
)
from issues.services.review import ReviewError, issue_snapshot, log_status_change, review_suggestion
from issues.tasks import embed_issue, triage_issue


class IssueViewSet(viewsets.ModelViewSet):
    """List, create, and read issues. Staff can also patch triage fields."""

    http_method_names = ["get", "post", "patch", "head", "options"]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_fields = ["status", "priority", "category"]
    search_fields = ["issue_title", "issue_description"]

    def get_queryset(self):
        issues = Issue.objects.all().order_by("-id")
        # Staff see every ticket. A reporter sees the ones they filed.
        if not self.request.user.is_staff:
            issues = issues.filter(reported_by=self.request.user)
        return issues

    def get_serializer_class(self):
        if self.action == "partial_update":
            return IssueUpdateSerializer
        return IssueSerializer

    def get_permissions(self):
        if self.action == "partial_update":
            return [IsAuthenticated(), IsStaffUser()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        issue = serializer.save(reported_by=self.request.user)
        issue_id = issue.id
        # Same rule as the form: queue work after the row is committed.
        transaction.on_commit(lambda: triage_issue.delay(issue_id))
        transaction.on_commit(lambda: embed_issue.delay(issue_id))

    def partial_update(self, request, *args, **kwargs):
        issue = self.get_object()
        before = issue_snapshot(issue)
        response = super().partial_update(request, *args, **kwargs)
        issue.refresh_from_db()
        log_status_change(issue, request.user, before)
        return response

    @action(detail=True, methods=["get"])
    def suggestions(self, request, pk=None):
        issue = self.get_object()
        rows = issue.suggestions.select_related("issue", "possible_duplicate").order_by("created_at")
        return Response(SuggestionSerializer(rows, many=True).data)

    @action(detail=True, methods=["get"])
    def audit(self, request, pk=None):
        issue = self.get_object()
        rows = issue.audit_logs.select_related("actor")
        return Response(AuditLogSerializer(rows, many=True).data)


class SuggestionViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff accept, edit, or reject one suggestion."""

    queryset = Suggestion.objects.select_related("issue")
    serializer_class = SuggestionSerializer
    permission_classes = [IsAuthenticated, IsStaffUser]

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        return self._review(request, "accepted")

    @action(detail=True, methods=["post"])
    def edit(self, request, pk=None):
        edits = {
            key: request.data[key]
            for key in ("category", "priority", "summary", "response")
            if key in request.data
        }
        return self._review(request, "edited", edits)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._review(request, "rejected")

    def _review(self, request, action, edits=None):
        suggestion = self.get_object()
        try:
            suggestion = review_suggestion(suggestion, request.user, action, edits)
        except ReviewError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(SuggestionSerializer(suggestion).data)
