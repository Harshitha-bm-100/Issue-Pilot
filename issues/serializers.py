from rest_framework import serializers

from issues.models import AuditLog, Issue, Suggestion
from issues.services.duplicates import cosine_similarity


class IssueSerializer(serializers.ModelSerializer):
    """Fields a reporter sends when they open a ticket."""

    class Meta:
        model = Issue
        fields = [
            "id",
            "issue_title",
            "issue_description",
            "status",
            "priority",
            "category",
            "reporter_name",
            "reporter_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "priority",
            "category",
            "created_at",
            "updated_at",
        ]


class IssueUpdateSerializer(serializers.ModelSerializer):
    """Staff can change the triage fields. The title stays as reported."""

    class Meta:
        model = Issue
        fields = ["status", "priority", "category"]


class SuggestionSerializer(serializers.ModelSerializer):
    duplicate_similarity = serializers.SerializerMethodField()

    class Meta:
        model = Suggestion
        fields = [
            "id",
            "issue",
            "suggested_category",
            "suggested_priority",
            "suggested_summary",
            "suggested_response",
            "possible_duplicate",
            "duplicate_similarity",
            "confidence",
            "status",
            "reviewed_by",
            "reviewed_at",
            "model_name",
            "raw_output",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "issue",
            "suggested_category",
            "suggested_priority",
            "suggested_summary",
            "suggested_response",
            "possible_duplicate",
            "confidence",
            "status",
            "reviewed_by",
            "reviewed_at",
            "model_name",
            "raw_output",
            "created_at",
        ]

    def get_duplicate_similarity(self, suggestion):
        other = suggestion.possible_duplicate
        if other is None:
            return None
        if suggestion.issue.embedding is None or other.embedding is None:
            return None
        return round(cosine_similarity(suggestion.issue.embedding, other.embedding), 4)


class AuditLogSerializer(serializers.ModelSerializer):
    actor = serializers.StringRelatedField()

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "issue",
            "suggestion",
            "actor",
            "action",
            "before",
            "after",
            "created_at",
        ]
        read_only_fields = fields
