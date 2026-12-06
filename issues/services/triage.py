"""Build a triage suggestion for one issue.

The model call goes through the Codex CLI (`codex exec`), which uses the
ChatGPT login already on this machine. No Anthropic key is required.

Callers ask for a dict and save it themselves. generate_suggestion returns
None when the model answers twice with JSON that does not match the schema.
If the CLI is missing, not logged in, or too slow, the keyword rules run
instead, so triage still produces a suggestion.
"""

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from typing import Literal

from issues.models import Issue

logger = logging.getLogger(__name__)

# Keyword answers are labeled so they are not mistaken for a model reply.
KEYWORD_MODEL_NAME = "keyword-rules"
# Used when CODEX_MODEL is unset. The CLI then uses the model in ~/.codex.
LLM_MODEL_NAME = "codex-cli"
# A Codex turn is an agent call, so this is longer than a single HTTP request.
LLM_TIMEOUT_SECONDS = 120.0

SCHEMA_PATH = Path(__file__).with_name("suggestion_schema.json")

_CATEGORY_RULES = (
    (("password", "login", "log in", "sign in"), Issue.Category.AUTH),
    (("bill", "invoice", "payment", "charge", "refund"), Issue.Category.BILLING),
    (("slow", "timeout", "lag", "freeze"), Issue.Category.PERFORMANCE),
    (("button", "layout", "screen", "css"), Issue.Category.UI),
)


class SuggestionPayload(BaseModel):
    """The only JSON shape we accept from the model.

    Extra keys are rejected. A value such as priority "super-high" cannot
    be stored, because it is not one of the Issue choices.
    """

    model_config = ConfigDict(extra="forbid")

    category: Literal["Auth", "Billing", "Performance", "UI", "OTHER"]
    priority: Literal["L", "M", "H", "U"]
    summary: str = Field(max_length=200)
    confidence: float = Field(ge=0, le=1)


def generate_suggestion(issue, *, fallback=True) -> dict | None:
    """Return a suggestion dict, or None if the model reply is unusable.

    None means the caller must not save a Suggestion. The issue stays
    in the queue for a person to triage.

    fallback=False raises LLMError when Codex cannot answer. The Celery
    task uses that so a dead CLI is retried instead of saved immediately.
    """
    load_dotenv()
    prompt = _prompt(issue)
    for attempt in range(2):
        try:
            raw = call_llm(prompt)
        except (LLMError, OSError, subprocess.TimeoutExpired) as exc:
            if not fallback:
                if isinstance(exc, LLMError):
                    raise
                raise LLMError(str(exc)) from exc
            # CLI missing, not logged in, or timed out. Do not block triage.
            logger.warning("Codex unavailable, using keyword triage: %s", exc)
            return keyword_suggestion(issue)

        try:
            data = SuggestionPayload.model_validate_json(raw)
        except ValidationError as exc:
            logger.warning("LLM suggestion failed validation: %s", exc)
            if attempt == 0:
                prompt = (
                    f"{_prompt(issue)}\n\n"
                    "Your previous reply was rejected:\n"
                    f"{exc}\n"
                    "Reply with one JSON object only, using the allowed values."
                )
                continue
            logger.error(
                "LLM suggestion rejected after retry; no suggestion saved for issue %s",
                getattr(issue, "pk", None),
            )
            return None

        return _from_payload(data, raw)

    return None


class LLMError(Exception):
    """Codex could not answer. The worker retries this, then uses keywords."""


def call_llm(prompt: str) -> str:
    """Ask `codex exec` for one reply. Raises LLMError when it cannot."""
    load_dotenv()
    binary = os.environ.get("CODEX_BIN") or shutil.which("codex")
    if not binary:
        raise LLMError("codex CLI is not on PATH")

    timeout = float(os.environ.get("CODEX_TIMEOUT", LLM_TIMEOUT_SECONDS))
    with tempfile.TemporaryDirectory() as tmp:
        # The reply is written here. An empty file means the CLI failed.
        out_path = Path(tmp) / "last.txt"
        command = [
            binary,
            "exec",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--color",
            "never",
            # Do not pop the desktop notify hook on every ticket.
            "-c",
            "notify=[]",
            "--output-schema",
            str(SCHEMA_PATH),
            "--output-last-message",
            str(out_path),
            # An empty directory, so the agent does not edit this project.
            "-C",
            tmp,
        ]
        model = os.environ.get("CODEX_MODEL")
        if model:
            command.extend(["-m", model])
        command.append(prompt)
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError("codex CLI timed out") from exc

        raw = out_path.read_text() if out_path.exists() else ""
        raw = raw.strip()
        if result.returncode != 0 or not raw:
            detail = (result.stderr or result.stdout or "").strip()
            raise LLMError(detail or f"codex exited {result.returncode}")
        return raw


def model_name() -> str:
    """Label stored on the suggestion. Not the keyword-rules label."""
    return os.environ.get("CODEX_MODEL") or LLM_MODEL_NAME


def _prompt(issue) -> str:
    return (
        "Triage this support issue. Reply with one JSON object and no other text.\n"
        'Use this shape: {"category": "Auth|Billing|Performance|UI|OTHER", '
        '"priority": "L|M|H|U", "summary": "<=200 chars", "confidence": 0..1}\n'
        "category must be exactly one of Auth, Billing, Performance, UI, OTHER.\n"
        "priority must be exactly one of L, M, H, U.\n"
        "summary must be 200 characters or fewer.\n"
        "confidence must be a number from 0 to 1.\n"
        f"Title: {issue.issue_title}\n"
        f"Description: {issue.issue_description}"
    )


def _from_payload(data: SuggestionPayload, raw: str) -> dict:
    category = data.category
    return {
        "suggested_category": category,
        "suggested_priority": data.priority,
        "suggested_summary": data.summary,
        "suggested_response": _response(category),
        "possible_duplicate_id": None,
        "confidence": data.confidence,
        "model_name": model_name(),
        "raw_output": raw,
    }


def keyword_suggestion(issue) -> dict:
    """The previous rules. Used only when the Codex CLI cannot answer."""
    text = f"{issue.issue_title}\n{issue.issue_description}".lower()
    category = _category_for(text)
    priority = _priority_for(text)
    summary = f"{Issue.Category(category).label}: {issue.issue_title}"[:200]
    response = _response(category)
    confidence = 0.4 if category == Issue.Category.OTHER else 0.85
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
        "model_name": KEYWORD_MODEL_NAME,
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
