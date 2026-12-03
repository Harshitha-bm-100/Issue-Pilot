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
    created_at = models.DateTimeField(auto_now = True)
    updated_at = models.DateTimeField(auto_now = True)

    def __str__(self):
        return self.issue_title





