import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from issues.models import AuditLog, Issue, Suggestion
from issues.services.review import ReviewError, review_suggestion
from issues.services.triage import KEYWORD_MODEL_NAME, LLMError, generate_suggestion
from issue_pilot.celery import app as celery_app
from issues.tasks import triage_issue


def _issue(**kwargs):
    defaults = {
        "issue_title": "Cannot log in",
        "issue_description": "The password field does nothing",
        "reporter_name": "Sam",
        "reporter_email": "sam@example.com",
    }
    defaults.update(kwargs)
    return Issue.objects.create(**defaults)


def _valid_json():
    return json.dumps({
        "category": "Auth",
        "priority": "H",
        "summary": "Login fails after a password reset.",
        "confidence": 0.9,
    })


def _bad_json():
    return json.dumps({
        "category": "Auth",
        "priority": "super-high",
        "summary": "Login fails.",
        "confidence": 0.9,
    })


class GenerateSuggestionTests(TestCase):
    @patch("issues.services.triage.call_llm", return_value=_valid_json())
    def test_valid_json_can_be_saved(self, call_llm):
        issue = _issue()
        suggestion = generate_suggestion(issue)

        self.assertEqual(call_llm.call_count, 1)
        saved = Suggestion.objects.create(
            issue=issue,
            suggested_category=suggestion["suggested_category"],
            suggested_priority=suggestion["suggested_priority"],
            suggested_summary=suggestion["suggested_summary"],
            suggested_response=suggestion["suggested_response"],
            confidence=suggestion["confidence"],
            model_name=suggestion["model_name"],
            raw_output=suggestion["raw_output"],
        )
        saved.refresh_from_db()
        self.assertEqual(saved.suggested_category, "Auth")
        self.assertEqual(saved.suggested_priority, "H")
        self.assertEqual(saved.confidence, 0.9)
        self.assertEqual(saved.raw_output, _valid_json())
        self.assertNotEqual(saved.model_name, KEYWORD_MODEL_NAME)

    @patch("issues.services.triage.call_llm", return_value=_bad_json())
    def test_invalid_enum_is_rejected_and_not_saved(self, call_llm):
        issue = _issue()
        with self.assertLogs("issues.services.triage", level="ERROR") as logs:
            suggestion = generate_suggestion(issue)

        self.assertIsNone(suggestion)
        self.assertEqual(call_llm.call_count, 2)
        self.assertEqual(Suggestion.objects.count(), 0)
        self.assertTrue(any("no suggestion saved" in line for line in logs.output))

    @patch("issues.services.triage.call_llm", side_effect=[_bad_json(), _valid_json()])
    def test_retry_uses_the_validation_error(self, call_llm):
        issue = _issue()
        suggestion = generate_suggestion(issue)

        self.assertEqual(call_llm.call_count, 2)
        retry_prompt = call_llm.call_args_list[1].args[0]
        self.assertIn("super-high", retry_prompt)
        self.assertEqual(suggestion["suggested_priority"], "H")
        self.assertEqual(suggestion["raw_output"], _valid_json())

    @patch("issues.services.triage.call_llm", side_effect=LLMError("timed out"))
    def test_timeout_uses_keyword_fallback(self, call_llm):
        issue = _issue()
        with self.assertLogs("issues.services.triage", level="WARNING"):
            suggestion = generate_suggestion(issue)

        self.assertEqual(call_llm.call_count, 1)
        self.assertEqual(suggestion["model_name"], KEYWORD_MODEL_NAME)
        self.assertEqual(suggestion["suggested_category"], Issue.Category.AUTH)
        self.assertEqual(suggestion["suggested_priority"], Issue.Priority.HIGH)

    @patch(
        "issues.services.triage.call_llm",
        side_effect=LLMError("codex CLI is not on PATH"),
    )
    def test_missing_cli_uses_keyword_fallback(self, call_llm):
        issue = _issue(issue_title="Page is slow", issue_description="The screen freezes")
        suggestion = generate_suggestion(issue)

        self.assertEqual(call_llm.call_count, 1)
        self.assertEqual(suggestion["model_name"], KEYWORD_MODEL_NAME)
        self.assertEqual(suggestion["suggested_category"], Issue.Category.PERFORMANCE)


def _staff():
    return get_user_model().objects.create_user(
        "ada",
        password="secret",
        is_staff=True,
    )


def _suggestion(issue, **kwargs):
    defaults = {
        "suggested_category": Issue.Category.BILLING,
        "suggested_priority": Issue.Priority.LOW,
        "suggested_summary": "Invoice looks wrong",
        "suggested_response": "We are checking this charge.",
        "model_name": "test-model",
        "raw_output": "{}",
    }
    defaults.update(kwargs)
    return Suggestion.objects.create(issue=issue, **defaults)


class ReviewSuggestionTests(TestCase):
    def test_accept_copies_fields_and_writes_one_audit_row(self):
        issue = _issue()
        suggestion = _suggestion(issue)
        user = _staff()

        review_suggestion(suggestion, user, "accepted")

        issue.refresh_from_db()
        suggestion.refresh_from_db()
        self.assertEqual(issue.category, Issue.Category.BILLING)
        self.assertEqual(issue.priority, Issue.Priority.LOW)
        self.assertEqual(issue.status, Issue.Status.TRIAGED)
        self.assertEqual(suggestion.status, Suggestion.Status.ACCEPTED)
        self.assertEqual(suggestion.reviewed_by, user)
        self.assertIsNotNone(suggestion.reviewed_at)
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.ACCEPTED)
        self.assertEqual(log.actor, user)
        self.assertEqual(log.before["category"], Issue.Category.AUTH)
        self.assertEqual(log.after["status"], Issue.Status.TRIAGED)
        self.assertEqual(log.after["category"], Issue.Category.BILLING)

    def test_edit_applies_staff_values(self):
        issue = _issue()
        suggestion = _suggestion(issue)

        review_suggestion(
            suggestion,
            _staff(),
            "edited",
            {
                "category": Issue.Category.UI,
                "priority": Issue.Priority.URGENT,
                "summary": "Button is off the screen",
                "response": "We will check that screen.",
            },
        )

        issue.refresh_from_db()
        suggestion.refresh_from_db()
        self.assertEqual(issue.category, Issue.Category.UI)
        self.assertEqual(issue.priority, Issue.Priority.URGENT)
        self.assertEqual(issue.status, Issue.Status.TRIAGED)
        self.assertEqual(suggestion.status, Suggestion.Status.EDITED)
        self.assertEqual(suggestion.suggested_summary, "Button is off the screen")
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.EDITED)
        self.assertEqual(log.after["priority"], Issue.Priority.URGENT)

    def test_reject_leaves_the_issue_and_writes_one_row(self):
        issue = _issue()
        suggestion = _suggestion(issue)
        before = (issue.status, issue.priority, issue.category)

        review_suggestion(suggestion, _staff(), "rejected")

        issue.refresh_from_db()
        suggestion.refresh_from_db()
        self.assertEqual((issue.status, issue.priority, issue.category), before)
        self.assertEqual(suggestion.status, Suggestion.Status.REJECTED)
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.REJECTED)
        self.assertEqual(log.before, log.after)

    def test_second_review_is_refused(self):
        suggestion = _suggestion(_issue())
        user = _staff()
        review_suggestion(suggestion, user, "accepted")

        with self.assertRaises(ReviewError):
            review_suggestion(suggestion, user, "rejected")

        self.assertEqual(AuditLog.objects.count(), 1)
        suggestion.refresh_from_db()
        self.assertEqual(suggestion.status, Suggestion.Status.ACCEPTED)

    def test_audit_row_cannot_be_updated(self):
        review_suggestion(_suggestion(_issue()), _staff(), "rejected")
        log = AuditLog.objects.get()
        log.action = AuditLog.Action.ACCEPTED
        with self.assertRaises(ValueError):
            log.save()


class IssueDetailReviewTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = _staff()
        self.client.force_login(self.user)
        self.issue = _issue()
        self.suggestion = _suggestion(self.issue)

    def test_accept_from_the_page_shows_the_audit_trail(self):
        response = self.client.post(
            f"/issues/{self.issue.pk}/",
            {"review_action": "accepted"},
        )
        self.assertRedirects(response, f"/issues/{self.issue.pk}/")
        page = self.client.get(f"/issues/{self.issue.pk}/")
        self.assertContains(page, "Accepted")
        self.assertContains(page, "ada")
        self.assertNotContains(page, "Pending suggestion")
        self.assertEqual(AuditLog.objects.count(), 1)

    def test_second_post_is_refused(self):
        self.client.post(
            f"/issues/{self.issue.pk}/",
            {"review_action": "accepted"},
        )
        again = self.client.post(
            f"/issues/{self.issue.pk}/",
            {
                "review_action": "rejected",
                "suggestion_id": self.suggestion.pk,
            },
            follow=True,
        )
        self.assertContains(again, "already reviewed")
        self.assertEqual(AuditLog.objects.count(), 1)
        self.suggestion.refresh_from_db()
        self.assertEqual(self.suggestion.status, Suggestion.Status.ACCEPTED)

    def test_status_save_writes_one_status_row(self):
        response = self.client.post(
            f"/issues/{self.issue.pk}/",
            {
                "review_action": "status",
                "status": Issue.Status.IN_PROG,
                "priority": self.issue.priority,
                "category": self.issue.category,
            },
        )
        self.assertRedirects(response, f"/issues/{self.issue.pk}/")
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.status, Issue.Status.IN_PROG)
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.STATUS_CHANGED)
        self.assertEqual(log.before["status"], Issue.Status.NEW)
        self.assertEqual(log.after["status"], Issue.Status.IN_PROG)
        self.assertIsNone(log.suggestion)

    def test_non_staff_cannot_review(self):
        person = get_user_model().objects.create_user("sam", password="secret")
        self.client.force_login(person)
        response = self.client.post(
            f"/issues/{self.issue.pk}/",
            {"review_action": "accepted"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(AuditLog.objects.count(), 0)


def _codex_answer():
    return {
        "suggested_category": Issue.Category.AUTH,
        "suggested_priority": Issue.Priority.HIGH,
        "suggested_summary": "Login fails",
        "suggested_response": "Try a password reset.",
        "possible_duplicate_id": None,
        "confidence": 0.9,
        "model_name": "codex-cli",
        "raw_output": "{}",
    }


class TriageTaskTests(TestCase):
    def setUp(self):
        self.issue = _issue()

    @patch("issues.tasks.generate_suggestion", return_value=_codex_answer())
    def test_saves_one_suggestion_and_one_audit_row(self, generate):
        triage_issue(self.issue.id)

        suggestion = Suggestion.objects.get()
        self.assertEqual(suggestion.model_name, "codex-cli")
        self.assertEqual(suggestion.status, Suggestion.Status.PENDING)
        log = AuditLog.objects.get()
        self.assertEqual(log.action, AuditLog.Action.AI_SUGGESTED)
        self.assertIsNone(log.actor)
        generate.assert_called_once()

    @patch("issues.tasks.generate_suggestion")
    def test_pending_suggestion_is_not_duplicated(self, generate):
        _suggestion(self.issue)

        triage_issue(self.issue.id)

        generate.assert_not_called()
        self.assertEqual(Suggestion.objects.count(), 1)

    @patch("time.sleep")
    @patch("issues.tasks.generate_suggestion", side_effect=LLMError("no key"))
    def test_llm_error_retries_then_uses_keywords(self, generate, _sleep):
        # Run inside this process so the test does not need Redis.
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = False
        triage_issue.delay(self.issue.id)

        # First try plus three retries. The last one saves the keyword rules.
        self.assertEqual(generate.call_count, 4)
        suggestion = Suggestion.objects.get()
        self.assertEqual(suggestion.model_name, KEYWORD_MODEL_NAME)
        self.assertEqual(AuditLog.objects.get().action, AuditLog.Action.AI_SUGGESTED)
        celery_app.conf.task_always_eager = False


class ReportQueuesTriageTests(TestCase):
    def setUp(self):
        self.client = Client()
        user = get_user_model().objects.create_user("reporter", password="secret")
        self.client.force_login(user)

    def _post(self):
        return self.client.post(
            "/issues/report/",
            {
                "issue_title": "Cannot log in",
                "issue_description": "The password field does nothing",
                "reporter_name": "Sam",
                "reporter_email": "sam@example.com",
            },
        )

    def test_submit_returns_before_a_suggestion_exists(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            response = self._post()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Suggestion.objects.count(), 0)
        self.assertEqual(len(callbacks), 2)

    @patch("issues.views.embed_issue.delay")
    @patch("issues.tasks.generate_suggestion", return_value=_codex_answer())
    def test_after_commit_the_suggestion_is_saved(self, _generate, _embed):
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = False
        with self.captureOnCommitCallbacks(execute=True):
            response = self._post()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Suggestion.objects.count(), 1)
        self.assertEqual(AuditLog.objects.get().action, AuditLog.Action.AI_SUGGESTED)
        celery_app.conf.task_always_eager = False
