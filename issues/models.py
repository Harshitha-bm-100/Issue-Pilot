from django.conf import settings
from django.db import models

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

    issue_title = models.CharField(max_length = 100, help_text = 'Enter the type of issue')
    issue_description = models.TextField(max_length = 500, help_text = 'Enter a short description defining the issue')
    status = models.CharField(choices = Status.choices, default = Status.NEW)
    # Medium and Other until someone triages the ticket. High and Auth
    # made every new report look urgent and already classified.
    priority = models.CharField(choices = Priority.choices, default = Priority.MED)
    category = models.CharField(choices = Category.choices, default = Category.OTHER)
    reporter_name = models.CharField(max_length = 50, help_text = 'Enter your name')
    reporter_email = models.EmailField(max_length = 50, help_text = 'Enter your email')
    # The account that filed the ticket. /issues/mine/ uses this, not the
    # typed email, so a reporter cannot see someone else's issues.
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reported_issues",
    )
    # Staff member working the ticket. Empty until someone assigns it.
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_issues",
    )
    # Set once, when the row is created. auto_now would move this on every
    # edit and break "newest first" ordering.
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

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

    # A suggestion belongs to one Issue - suggestion.issue
    # An Issue can have multiple Suggestions. issue.suggestions.all()
    # ForeignKey is a one-to-many relationship - one Issue can have many Suggestions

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
        settings.AUTH_USER_MODEL, # use the User model configured for this project.
        #The User model stores accounts that can log in to the application. This is a Django built-in model.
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





