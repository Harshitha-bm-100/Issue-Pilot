"""Find an older issue that means the same thing as a new one.

The embedding model is all-MiniLM-L6-v2. It runs on this machine, on CPU.
Cosine distance comes from pgvector: 0 means the same meaning, and
similarity is 1 minus that distance.

DUPLICATE_THRESHOLD is 0.60. Twenty hand-labeled pairs were scored:
the ten paraphrases landed between 0.65 and 0.91, and the ten unrelated
pairs landed between 0.07 and 0.26. 0.85 was too high — "can't sign in"
versus "login fails" scored 0.75 and would have been missed. 0.60 sits
in the empty gap, so a match is shown to staff and nothing is closed.
"""

import logging

from django.db import transaction
from pgvector.django import CosineDistance

from issues.models import Issue, Suggestion

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "all-MiniLM-L6-v2"
DUPLICATE_THRESHOLD = 0.60

_model = None


def embed_text(text: str) -> list[float]:
    """Turn one piece of text into a 384-number vector."""
    model = _load_model()
    vector = model.encode(text, normalize_embeddings=True)
    return vector.tolist()


def link_duplicate(issue_id):
    """Point the pending suggestion at the closest issue, when it is close enough."""
    with transaction.atomic():
        issue = Issue.objects.select_for_update().get(pk=issue_id)
        if issue.embedding is None:
            return None
        suggestion = (
            issue.suggestions.select_for_update()
            .filter(status=Suggestion.Status.PENDING, possible_duplicate__isnull=True)
            .order_by("-created_at")
            .first()
        )
        if suggestion is None:
            return None
        match = closest_issue(issue)
        if match is None:
            return None
        suggestion.possible_duplicate = match
        suggestion.save(update_fields=["possible_duplicate"])
        return match


def closest_issue(issue):
    """Return the nearest other issue, or None when nothing clears the threshold."""
    if issue.embedding is None:
        return None
    match = (
        Issue.objects.exclude(pk=issue.pk)
        .exclude(embedding=None)
        .annotate(dist=CosineDistance("embedding", issue.embedding))
        .order_by("dist")
        .first()
    )
    if match is None:
        return None
    similarity = 1 - match.dist
    if similarity < DUPLICATE_THRESHOLD:
        return None
    return match


def duplicate_label(suggestion):
    """Text for the review page: which issue, and how similar it is."""
    other = suggestion.possible_duplicate
    if other is None:
        return None
    percent = None
    if suggestion.issue.embedding is not None and other.embedding is not None:
        percent = round(cosine_similarity(suggestion.issue.embedding, other.embedding) * 100)
    return {
        "id": other.pk,
        "title": other.issue_title,
        "percent": percent,
    }


def cosine_similarity(left, right) -> float:
    pairs = zip(left, right)
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for a, b in pairs:
        dot += a * b
        left_norm += a * a
        right_norm += b * b
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / ((left_norm ** 0.5) * (right_norm ** 0.5))


def _load_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        logger.info("Loading embedding model %s", EMBEDDING_MODEL)
        # CPU. The Mac GPU build crashes on this OS during the first encode.
        _model = SentenceTransformer(EMBEDDING_MODEL, device="cpu")
    return _model
