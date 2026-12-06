from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from unittest.mock import patch

from issues.models import AuditLog, Issue, Suggestion


def _user(username, staff=False):
    return get_user_model().objects.create_user(
        username,
        password="secret",
        is_staff=staff,
    )


def _issue(owner, **kwargs):
    defaults = {
        "issue_title": "Cannot log in",
        "issue_description": "The password field does nothing",
        "reporter_name": "Sam",
        "reporter_email": "sam@example.com",
        "reported_by": owner,
    }
    defaults.update(kwargs)
    return Issue.objects.create(**defaults)


def _suggestion(issue):
    return Suggestion.objects.create(
        issue=issue,
        suggested_category=Issue.Category.BILLING,
        suggested_priority=Issue.Priority.LOW,
        suggested_summary="Invoice looks wrong",
        suggested_response="We are checking this charge.",
        model_name="codex-cli",
        raw_output="{}",
    )


class ApiAuthTests(TestCase):
    def test_missing_token_is_401(self):
        response = APIClient().get("/api/issues/")
        self.assertEqual(response.status_code, 401)

    def test_token_login(self):
        _user("ada", staff=True)
        response = APIClient().post(
            "/api/auth/token/",
            {"username": "ada", "password": "secret"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.data)


class ApiIssueTests(TestCase):
    def setUp(self):
        self.staff = _user("ada", staff=True)
        self.reporter = _user("sam")
        self.staff_client = APIClient()
        self.staff_client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.staff).key}")
        self.reporter_client = APIClient()
        self.reporter_client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.reporter).key}"
        )

    def test_reporter_sees_only_their_issues(self):
        mine = _issue(self.reporter, issue_title="Mine")
        _issue(self.staff, issue_title="Not mine")

        response = self.reporter_client.get("/api/issues/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], mine.id)

    def test_staff_can_filter_and_search(self):
        _issue(self.reporter, issue_title="Invoice doubled", status=Issue.Status.NEW, category=Issue.Category.BILLING)
        _issue(self.reporter, issue_title="Button overlap", status=Issue.Status.TRIAGED, category=Issue.Category.UI)

        filtered = self.staff_client.get("/api/issues/", {"category": "Billing"})
        self.assertEqual(filtered.data["count"], 1)
        found = self.staff_client.get("/api/issues/", {"search": "Button"})
        self.assertEqual(found.data["count"], 1)
        self.assertEqual(found.data["results"][0]["issue_title"], "Button overlap")

    @patch("issues.api.embed_issue.delay")
    @patch("issues.api.triage_issue.delay")
    def test_create_enqueues_triage_after_commit(self, delay, embed):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.reporter_client.post(
                "/api/issues/",
                {
                    "issue_title": "Charged twice",
                    "issue_description": "The invoice lists two payments",
                    "reporter_name": "Sam",
                    "reporter_email": "sam@example.com",
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201)
        issue = Issue.objects.get(pk=response.data["id"])
        self.assertEqual(issue.reported_by, self.reporter)
        delay.assert_called_once_with(issue.id)
        embed.assert_called_once_with(issue.id)

    def test_non_staff_cannot_patch(self):
        issue = _issue(self.reporter)
        response = self.reporter_client.patch(
            f"/api/issues/{issue.id}/",
            {"status": Issue.Status.TRIAGED},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_staff_patch_writes_one_audit_row(self):
        issue = _issue(self.reporter)
        response = self.staff_client.patch(
            f"/api/issues/{issue.id}/",
            {"status": Issue.Status.IN_PROG},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        issue.refresh_from_db()
        self.assertEqual(issue.status, Issue.Status.IN_PROG)
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.STATUS_CHANGED)


class ApiReviewTests(TestCase):
    def setUp(self):
        self.staff = _user("ada", staff=True)
        self.reporter = _user("sam")
        self.staff_client = APIClient()
        self.staff_client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.staff).key}")
        self.reporter_client = APIClient()
        self.reporter_client.credentials(
            HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.reporter).key}"
        )
        self.issue = _issue(self.reporter)
        self.suggestion = _suggestion(self.issue)

    def test_non_staff_review_is_403(self):
        response = self.reporter_client.post(f"/api/suggestions/{self.suggestion.id}/accept/")
        self.assertEqual(response.status_code, 403)
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.status, Suggestion.Status.PENDING)

    def test_accept_updates_the_issue_and_audit_log(self):
        response = self.staff_client.post(f"/api/suggestions/{self.suggestion.id}/accept/")

        self.assertEqual(response.status_code, 200)
        self.issue.refresh_from_db()
        self.suggestion.refresh_from_db()
        self.assertEqual(self.issue.status, Issue.Status.TRIAGED)
        self.assertEqual(self.issue.category, Issue.Category.BILLING)
        self.assertEqual(self.suggestion.status, Suggestion.Status.ACCEPTED)
        self.assertEqual(AuditLog.objects.get().action, AuditLog.Action.ACCEPTED)

        again = self.staff_client.post(f"/api/suggestions/{self.suggestion.id}/reject/")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_suggestions_and_audit_are_readable(self):
        self.staff_client.post(f"/api/suggestions/{self.suggestion.id}/reject/")
        suggestions = self.reporter_client.get(f"/api/issues/{self.issue.id}/suggestions/")
        audit = self.reporter_client.get(f"/api/issues/{self.issue.id}/audit/")

        self.assertEqual(suggestions.status_code, 200)
        self.assertEqual(suggestions.data[0]["status"], "rejected")
        self.assertEqual(audit.status_code, 200)
        self.assertEqual(audit.data[0]["action"], "rejected")
