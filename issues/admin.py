from django.contrib import admin
from .models import AuditLog, Issue, Suggestion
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


@admin.register(Suggestion)
class SuggestionAdmin(admin.ModelAdmin):
    list_display = ("issue", "status", "model_name", "created_at")
    list_filter = ("status",)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    # Read-only on purpose. The log is a history, not a form to edit.
    list_display = ("issue", "action", "actor", "created_at")
    readonly_fields = (
        "issue",
        "suggestion",
        "actor",
        "action",
        "before",
        "after",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        extra_context["show_save"] = False
        extra_context["show_save_and_continue"] = False
        extra_context["show_save_and_add_another"] = False
        extra_context["show_delete"] = False
        return super().change_view(request, object_id, form_url, extra_context)
    
