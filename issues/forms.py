from django import forms
from django.contrib.auth import get_user_model

from .models import Issue

User = get_user_model()


class IssueForm(forms.ModelForm):
    class Meta:
        model = Issue
        fields = ["issue_title", "issue_description", "reporter_name", "reporter_email"]


class update_IssueForm(forms.ModelForm):
    class Meta:
        model = Issue
        fields = ["status", "priority", "category", "assigned_to"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only staff can own a ticket. Blank means nobody is assigned yet.
        self.fields["assigned_to"].queryset = User.objects.filter(is_staff=True).order_by("username")
        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].empty_label = "Unassigned"