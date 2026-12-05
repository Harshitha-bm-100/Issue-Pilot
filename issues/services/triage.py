"""Build a triage suggestion for one issue.

This is not a view and not a model method. Callers ask for a dict and
decide what to do with it. When a real model API replaces the keyword
rules, only generate_suggestion changes.
"""

import json

from issues.models import Issue

# Stored on Suggestion.model_name. A later API call will use its own name.
MODEL_NAME = "keyword-rules"

# First match wins. The stored category is Issue's code, so Authentication
# is "Auth", not the word "Authentication".
_CATEGORY_RULES = (
    (("password", "login", "log in", "sign in"), Issue.Category.AUTH),
    (("bill", "invoice", "payment", "charge", "refund"), Issue.Category.BILLING),
    (("slow", "timeout", "lag", "freeze"), Issue.Category.PERFORMANCE),
    (("button", "layout", "screen", "css"), Issue.Category.UI),
)


def generate_suggestion(issue) -> dict:
    """Return the suggestion for this issue. Does not save it."""
    text = f"{issue.issue_title}\n{issue.issue_description}".lower()
    category = _category_for(text)
    priority = _priority_for(text)
    summary = f"{Issue.Category(category).label}: {issue.issue_title}"
    response = _response(category)
    # Higher when a keyword matched, lower when we fell back to Other.
    confidence = 0.4 if category == Issue.Category.OTHER else 0.85

    # Verbatim text of this answer. Callers store it and do not rebuild it.
    raw = {
        "suggested_category": category,
        "suggested_priority": priority,
        "suggested_summary": summary,
        "suggested_response": response,
        "possible_duplicate_id": None,
        "confidence": confidence,
    }
    return {
        **raw,
        "model_name": MODEL_NAME,
        "raw_output": json.dumps(raw, indent=2),
    }


def _category_for(text):
    for words, category in _CATEGORY_RULES:
        if any(word in text for word in words):
            return category
    return Issue.Category.OTHER


def _priority_for(text):
    if any(word in text for word in ("urgent", "asap", "crash", "down")):
        return Issue.Priority.URGENT
    if any(word in text for word in ("cannot", "can't", "fail", "error", "broken")):
        return Issue.Priority.HIGH
    return Issue.Priority.MED


def _response(category):
    replies = {
        Issue.Category.AUTH: (
            "Try a password reset, then sign in again. "
            "Reply here if it still fails."
        ),
        Issue.Category.BILLING: (
            "We are checking this charge and will follow up on this ticket."
        ),
        Issue.Category.PERFORMANCE: (
            "We are looking into the slowdown and will update this ticket."
        ),
        Issue.Category.UI: (
            "Thanks for the layout report. We will check that screen."
        ),
    }
    return replies.get(
        category,
        "Thanks for the report. We will review this ticket and follow up.",
    )
