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


class SuggestionEditForm(forms.Form):
    """Staff values used when they edit a suggestion before applying it."""

    category = forms.ChoiceField(choices=Issue.Category.choices)
    priority = forms.ChoiceField(choices=Issue.Priority.choices)
    summary = forms.CharField(max_length=200, required=False, widget=forms.Textarea)
    response = forms.CharField(required=False, widget=forms.Textarea)