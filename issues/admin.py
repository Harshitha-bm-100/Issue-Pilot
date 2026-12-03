from django.contrib import admin
from .models import Issue 
# Register your models here.

@admin.register(Issue)
class IssueAdmin(admin.ModelAdmin):
    list_display = (
        "issue_title",
        "reporter_name",
        "status",
        "priority",
        "category",
        "created_at",
    )
    list_filter = ("status", "priority", "category")
    search_fields = ("issue_title", "issue_description", "reporter_email")
    
