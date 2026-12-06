"""Staff decisions on a suggestion, and the audit row that records each one.

Views and a later API call this module. The rules live here so both
callers stay in step: one review, one log row, no second decision.
"""

from django.db import transaction
from django.utils import timezone

from issues.models import AuditLog, Issue, Suggestion


class ReviewError(Exception):
    """A review the service will not apply. Nothing is saved."""


def review_suggestion(suggestion, user, action, edits=None):
    """Accept, edit, or reject one pending suggestion.

    action is "accepted", "edited", or "rejected".
    edits is used only for "edited": category, priority, summary, response.
    Raises ReviewError if this suggestion was already reviewed.
    """
    if action not in (
        AuditLog.Action.ACCEPTED,
        AuditLog.Action.EDITED,
        AuditLog.Action.REJECTED,
    ):
        raise ReviewError("Action must be accepted, edited, or rejected.")

    with transaction.atomic():
        suggestion = (
            Suggestion.objects.select_for_update()
            .select_related("issue")
            .get(pk=suggestion.pk)
        )
        if suggestion.status != Suggestion.Status.PENDING:
            raise ReviewError("This suggestion was already reviewed.")

        issue = suggestion.issue
        before = issue_snapshot(issue)

        if action == AuditLog.Action.ACCEPTED:
            _copy_onto_issue(
                issue,
                suggestion.suggested_category,
                suggestion.suggested_priority,
            )
            issue.save()
            suggestion.status = Suggestion.Status.ACCEPTED
            after = issue_snapshot(issue)
        elif action == AuditLog.Action.EDITED:
            values = _edited_values(suggestion, edits or {})
            suggestion.suggested_category = values["category"]
            suggestion.suggested_priority = values["priority"]
            suggestion.suggested_summary = values["summary"]
            suggestion.suggested_response = values["response"]
            _copy_onto_issue(issue, values["category"], values["priority"])
            issue.save()
            suggestion.status = Suggestion.Status.EDITED
            after = issue_snapshot(issue)
        else:
            suggestion.status = Suggestion.Status.REJECTED
            after = before

        suggestion.reviewed_by = user
        suggestion.reviewed_at = timezone.now()
        suggestion.save()
        AuditLog.objects.create(
            issue=issue,
            suggestion=suggestion,
            actor=user,
            action=action,
            before=before,
            after=after,
        )
        return suggestion


def record_ai_suggestion(issue, data):
    """Store one model answer and the audit row that says the AI wrote it."""
    with transaction.atomic():
        suggestion = Suggestion.objects.create(
            issue=issue,
            suggested_category=data["suggested_category"],
            suggested_priority=data["suggested_priority"],
            suggested_summary=data["suggested_summary"],
            suggested_response=data["suggested_response"],
            possible_duplicate_id=data.get("possible_duplicate_id"),
            confidence=data.get("confidence"),
            model_name=data["model_name"],
            raw_output=data["raw_output"],
        )
        AuditLog.objects.create(
            issue=issue,
            suggestion=suggestion,
            actor=None,
            action=AuditLog.Action.AI_SUGGESTED,
            before={},
            after={
                "category": suggestion.suggested_category,
                "priority": suggestion.suggested_priority,
                "summary": suggestion.suggested_summary,
                "confidence": suggestion.confidence,
            },
        )
        return suggestion


def log_status_change(issue, user, before):
    """Write one audit row when staff save the issue form and a field changed."""
    after = issue_snapshot(issue)
    if before == after:
        return None
    actor = user if getattr(user, "is_authenticated", False) else None
    return AuditLog.objects.create(
        issue=issue,
        suggestion=None,
        actor=actor,
        action=AuditLog.Action.STATUS_CHANGED,
        before=before,
        after=after,
    )


def issue_snapshot(issue):
    """The issue fields a review or a status save is allowed to change."""
    return {
        "status": issue.status,
        "priority": issue.priority,
        "category": issue.category,
    }


def _copy_onto_issue(issue, category, priority):
    # Issue has no columns for summary or response. Those stay on the
    # suggestion. Copying them onto the title would erase the report.
    if category:
        issue.category = category
    if priority:
        issue.priority = priority
    issue.status = Issue.Status.TRIAGED


def _edited_values(suggestion, edits):
    category = edits.get("category") or suggestion.suggested_category
    priority = edits.get("priority") or suggestion.suggested_priority
    _require_choice(category, Issue.Category, "category")
    _require_choice(priority, Issue.Priority, "priority")
    summary = edits.get("summary", suggestion.suggested_summary)
    response = edits.get("response", suggestion.suggested_response)
    return {
        "category": category,
        "priority": priority,
        "summary": summary,
        "response": response,
    }


def _require_choice(value, choices, label):
    allowed = {item.value for item in choices}
    if value not in allowed:
        raise ReviewError(f"{label} must be one of: {', '.join(allowed)}.")
