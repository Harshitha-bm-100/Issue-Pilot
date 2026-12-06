from django.conf import settings
from django.db import models
from pgvector.django import HnswIndex, VectorField

# Create your models here.
class Issue(models.Model):
    class Status(models.TextChoices):
        NEW = 'N', 'New'
        TRIAGED = 'T', 'Triaged'
        IN_PROG = 'IP', 'In Progress'
        RESOLVED = 'R', 'Resolved'
        CLOSED = 'C', 'Closed'
    
    class Priority(models.TextChoices):
        LOW = 'L', 'Low'
        MED = 'M', 'Medium'
        HIGH = 'H', 'High'
        URGENT = 'U', 'Urgent'
    
    class Category(models.TextChoices):
        AUTH = 'Auth', 'Auth'
        BILLING = 'Billing', "Billing"
        PERFORMANCE = "Performance", "Performance"
        UI = "UI", "UI"
        OTHER = "OTHER", "OTHER"

    def IssueType(self):
        return {
            'Title' : self.issue_title,
            'Description' : self.issue_description,
        }

    def reporter(self):
        return {
            'Name' : self.reporter_name,
            'Email' : self.reporter_email,
        }
    
    issue_title = models.CharField(max_length = 100, help_text = 'Enter the type of issue')
    issue_description = models.TextField(max_length = 500, help_text = 'Enter a short description defining the issue')
    status = models.CharField(choices = Status.choices, default = Status.NEW)
    priority = models.CharField(choices = Priority.choices, default = Priority.HIGH)
    category = models.CharField(choices = Category.choices, default = Category.AUTH)
    reporter_name = models.CharField(max_length = 50, help_text = 'Enter your name')
    reporter_email = models.EmailField(max_length = 50, help_text = 'Enter your email')
    # The account that filed this ticket. Null on older rows. The API uses
    # it so a reporter only sees their own issues.
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reported_issues",
    )
    created_at = models.DateTimeField(auto_now = True)
    updated_at = models.DateTimeField(auto_now = True)
    # Meaning of the title and description. Null until the embed task runs.
    # 384 is the size of all-MiniLM-L6-v2.
    embedding = VectorField(dimensions=384, null=True, blank=True)

    class Meta:
        indexes = [
            HnswIndex(
                name="issue_embedding_hnsw",
                fields=["embedding"],
                m=16,
                ef_construction=64,
                opclasses=["vector_cosine_ops"],
            )
        ]

    def __str__(self):
        return self.issue_title


class Suggestion(models.Model):
    # One row holds the whole AI answer for an issue: category, priority,
    # summary, and response together.
    #
    # A separate row per field would only matter later, if a reviewer needs
    # to accept the category and reject the priority on their own. For now
    # the model returns one answer and the reviewer accepts, edits, or
    # rejects that answer as a set.
    #
    # issue is a foreign key, not a one-to-one link, so a later run can
    # store another full suggestion for the same issue without deleting
    # the earlier one.

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        EDITED = "edited", "Edited"
        REJECTED = "rejected", "Rejected"

    # The issue this suggestion belongs to. Delete the suggestion if that
    # issue is deleted.
    issue = models.ForeignKey(
        Issue,
        on_delete=models.CASCADE,
        related_name="suggestions",
    )

    # Suggested values use the same choices as Issue. Blank means the model
    # did not suggest that field.
    suggested_category = models.CharField(
        max_length=20,
        choices=Issue.Category.choices,
        blank=True,
    )
    suggested_priority = models.CharField(
        max_length=1,
        choices=Issue.Priority.choices,
        blank=True,
    )
    suggested_summary = models.TextField(blank=True)
    suggested_response = models.TextField(blank=True)

    # Another issue this ticket might duplicate. Null when there is no match.
    # SET_NULL keeps this suggestion if that other issue is deleted.
    possible_duplicate = models.ForeignKey(
        Issue,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="duplicate_suggestions",
    )

    # How sure the model was, usually between 0 and 1. Optional.
    confidence = models.FloatField(null=True, blank=True)

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )

    # Who reviewed it, and when. Both stay empty until a person decides.
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reviewed_suggestions",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    # What the AI actually returned, kept verbatim for later checks.
    model_name = models.CharField(max_length=100)
    raw_output = models.TextField()

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Suggestion for {self.issue}"


class AuditLog(models.Model):
    # One row per decision. Rows are written once and then left alone,
    # so the history of an issue cannot be rewritten later.

    class Action(models.TextChoices):
        AI_SUGGESTED = "ai_suggested", "AI suggested"
        ACCEPTED = "accepted", "Accepted"
        EDITED = "edited", "Edited"
        REJECTED = "rejected", "Rejected"
        STATUS_CHANGED = "status_changed", "Status changed"

    issue = models.ForeignKey(
        Issue,
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )
    # Null when the decision was a manual status change, or when the
    # suggestion row itself was removed later.
    suggestion = models.ForeignKey(
        Suggestion,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    # Null when the actor is the model, not a person.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("Audit log rows cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log rows cannot be deleted.")

    def __str__(self):
        return f"{self.action} on issue {self.issue_id}"





