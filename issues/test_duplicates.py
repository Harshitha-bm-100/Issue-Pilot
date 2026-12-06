from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from issues.models import Issue, Suggestion
from issues.services.duplicates import DUPLICATE_THRESHOLD, link_duplicate
from issues.tasks import embed_issue


def _vector(slot):
    values = [0.0] * 384
    values[slot] = 1.0
    return values


def _issue(title, description, slot=None):
    issue = Issue.objects.create(
        issue_title=title,
        issue_description=description,
        reporter_name="Sam",
        reporter_email="sam@example.com",
    )
    if slot is not None:
        issue.embedding = _vector(slot)
        issue.save(update_fields=["embedding"])
    return issue


def _pending(issue):
    return Suggestion.objects.create(
        issue=issue,
        suggested_category=Issue.Category.OTHER,
        suggested_priority=Issue.Priority.MED,
        suggested_summary=title_summary(issue),
        suggested_response="Thanks, we will look.",
        model_name="test",
        raw_output="{}",
    )


def title_summary(issue):
    return issue.issue_title[:200]


class DuplicateLinkTests(TestCase):
    def test_paraphrase_vectors_are_flagged(self):
        older = _issue("Can't sign in", "The login page rejects me", slot=0)
        newer = _issue("Login fails", "I cannot authenticate", slot=0)
        suggestion = _pending(newer)

        link_duplicate(newer.id)

        suggestion.refresh_from_db()
        self.assertEqual(suggestion.possible_duplicate, older)

    def test_unrelated_vectors_are_not_flagged(self):
        _issue("Can't sign in", "The login page rejects me", slot=0)
        newer = _issue("Invoice is wrong", "I was billed twice", slot=1)
        suggestion = _pending(newer)

        link_duplicate(newer.id)

        suggestion.refresh_from_db()
        self.assertIsNone(suggestion.possible_duplicate)

    @patch("issues.tasks.embed_text", return_value=_vector(0))
    def test_embed_task_saves_the_vector_and_links(self, _embed):
        older = _issue("Can't sign in", "The login page rejects me", slot=0)
        newer = _issue("Login fails", "I cannot authenticate")
        suggestion = _pending(newer)

        embed_issue(newer.id)

        newer.refresh_from_db()
        suggestion.refresh_from_db()
        self.assertAlmostEqual(newer.embedding[0], 1.0)
        self.assertEqual(suggestion.possible_duplicate, older)

    def test_api_returns_the_match(self):
        user = get_user_model().objects.create_user("ada", password="secret", is_staff=True)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=user).key}")
        older = _issue("Can't sign in", "The login page rejects me", slot=0)
        newer = _issue("Login fails", "I cannot authenticate", slot=0)
        suggestion = _pending(newer)
        link_duplicate(newer.id)

        response = client.get(f"/api/issues/{newer.id}/suggestions/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["id"], suggestion.id)
        self.assertEqual(response.data[0]["possible_duplicate"], older.id)
        self.assertGreaterEqual(response.data[0]["duplicate_similarity"], DUPLICATE_THRESHOLD)

    def test_real_paraphrase_is_flagged_and_unrelated_is_not(self):
        older = _issue("Can't sign in", "The password is rejected")
        newer = _issue("Login fails", "I cannot authenticate")
        other = _issue("Charged twice", "The card was billed two times")
        embed_issue(older.id)
        login = _pending(newer)
        embed_issue(newer.id)
        login.refresh_from_db()
        self.assertEqual(login.possible_duplicate, older)

        billing = _pending(other)
        embed_issue(other.id)
        billing.refresh_from_db()
        self.assertIsNone(billing.possible_duplicate)
