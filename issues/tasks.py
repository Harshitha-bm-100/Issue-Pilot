"""Background triage. The web request only queues this; it does not wait."""

import logging

from celery import shared_task

from issues.models import Issue, Suggestion
from issues.services.duplicates import embed_text, link_duplicate
from issues.services.review import record_ai_suggestion
from issues.services.triage import LLMError, generate_suggestion, keyword_suggestion

logger = logging.getLogger(__name__)


@shared_task(bind=True, autoretry_for=(LLMError,), retry_backoff=True, max_retries=3)
def triage_issue(self, issue_id):
    """Load the issue by id, ask Codex, and store one pending suggestion.

    A pending suggestion means this issue was already triaged, so a retry
    or a second delivery does nothing.
    """
    try:
        issue = Issue.objects.get(pk=issue_id)
    except Issue.DoesNotExist:
        logger.warning("Issue %s no longer exists", issue_id)
        return

    if _pending(issue):
        return

    try:
        # fallback=False so a dead Codex raises and Celery retries.
        data = generate_suggestion(issue, fallback=False)
    except LLMError:
        if self.request.retries < self.max_retries:
            raise
        logger.warning("Codex failed after retries; using keyword triage for %s", issue_id)
        data = keyword_suggestion(issue)

    # Bad JSON twice: nothing to save. The issue stays for a person.
    if not data or _pending(issue):
        return

    record_ai_suggestion(issue, data)
    link_duplicate(issue_id)


@shared_task
def embed_issue(issue_id):
    """Store a vector for this issue, then look for a duplicate."""
    try:
        issue = Issue.objects.get(pk=issue_id)
    except Issue.DoesNotExist:
        logger.warning("Issue %s no longer exists", issue_id)
        return
    issue.embedding = embed_text(f"{issue.issue_title}\n{issue.issue_description}")
    issue.save(update_fields=["embedding"])
    link_duplicate(issue_id)


def _pending(issue):
    return issue.suggestions.filter(status=Suggestion.Status.PENDING).exists()
