from django import forms
from .models import Issue

class IssueForm(forms.ModelForm):
    class Meta:
        model = Issue
        fields = ["issue_title", "issue_description", "reporter_name", "reporter_email"]


class update_IssueForm(forms.ModelForm):
    class Meta:
        model = Issue
        fields = ['status', 'priority', 'category']