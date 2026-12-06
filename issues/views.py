from django.db import transaction
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, HttpResponseForbidden
from django.contrib import messages
from .forms import IssueForm, SuggestionEditForm, update_IssueForm
from django.contrib.auth.decorators import login_required
from .models import Issue, Suggestion
from .services.duplicates import duplicate_label
from .services.review import (
    ReviewError,
    issue_snapshot,
    log_status_change,
    review_suggestion,
)
from .tasks import embed_issue, triage_issue
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger


# Create your views here.
def home(request):
    return HttpResponse("IssuePilot")

@login_required
def report_issue(request):
    if request.method == 'POST':
        form = IssueForm(request.POST)
        if form.is_valid():
            issue = form.save(commit=False)
            issue.reported_by = request.user
            issue.save()
            # Queue only after the row is committed. Otherwise the worker
            # can start before this issue exists.
            issue_id = issue.id
            transaction.on_commit(lambda: triage_issue.delay(issue_id))
            transaction.on_commit(lambda: embed_issue.delay(issue_id))
            #messages.success(request, 'Issue submitted sucessfully')
            #return redirect("report_issue")
            return redirect(issue_thanks, pk=issue.pk)
    else:
        form = IssueForm()
    return render(request, "issues/report_issue.html", {"form": form})

def issue_thanks(request, pk):
    return HttpResponse(f"thanks, your ticket is {pk}")

def issue_list(request):
    #.order_by("created_at")   # Oldest first
    #.order_by("-created_at")  # Newest first
    issues = Issue.objects.all().order_by("-created_at")

    # request.GET.get - url query parameters
    # request.GET.get('status') - get the value of the status query parameter from the URL
    status = request.GET.get('status')
    if status:
        issues = Issue.objects.filter(status=status)

    # GET params and queryset filtering 
    # GET request means the browser is asking the server to show or retrieve something, like the issue list.
    # get is used to get the value of a query parameter from the URL.

    priority = request.GET.get('priority')
    if priority:
        issues = Issue.objects.filter(priority=priority)

    category = request.GET.get("category")
    if category:
        issues = issues.filter(category=category)

    p = Paginator(issues, 10) # 10 issues per page
    # get page number from the URL
    page_num = request.GET.get('page')
    # get the page object from the paginator
    page_obj = p.get_page(page_num)

    return render(request, "issues/issue_list.html", {"page_obj": page_obj})


def issue_detail(request, pk):
    issue = get_object_or_404(Issue, pk=pk)
    suggestion = (
        issue.suggestions.filter(status=Suggestion.Status.PENDING)
        .select_related("possible_duplicate")
        .order_by("-created_at")
        .first()
    )
    edit_form = (
        SuggestionEditForm(initial=_edit_initial(suggestion)) if suggestion else None
    )
    if request.method == "POST":
        if not request.user.is_staff:
            return HttpResponseForbidden("Only staff can change an issue.")
        action = request.POST.get("review_action")
        if action in ("accepted", "edited", "rejected"):
            return _review_post(request, issue, suggestion, action, edit_form)
        before = issue_snapshot(issue)
        form = update_IssueForm(request.POST, instance=issue)
        if form.is_valid():
            form.save()
            log_status_change(issue, request.user, before)
            return redirect("issue_detail", pk=issue.pk)
    else:
        form = update_IssueForm(instance=issue)
    return _detail_page(request, issue, suggestion, form, edit_form)


def _review_post(request, issue, suggestion, action, edit_form):
    suggestion_id = request.POST.get("suggestion_id")
    if suggestion_id:
        suggestion = get_object_or_404(Suggestion, pk=suggestion_id, issue=issue)
    if suggestion is None:
        messages.error(request, "There is no pending suggestion to review.")
        return redirect("issue_detail", pk=issue.pk)
    edits = None
    if action == "edited":
        edit_form = SuggestionEditForm(request.POST)
        if not edit_form.is_valid():
            form = update_IssueForm(instance=issue)
            return _detail_page(request, issue, suggestion, form, edit_form)
        edits = edit_form.cleaned_data
    try:
        review_suggestion(suggestion, request.user, action, edits)
    except ReviewError as exc:
        messages.error(request, str(exc))
    return redirect("issue_detail", pk=issue.pk)


def _detail_page(request, issue, suggestion, form, edit_form):
    logs = issue.audit_logs.select_related("actor")
    return render(
        request,
        "issues/issue_detail.html",
        {
            "issue": issue,
            "form": form,
            "suggestion": suggestion,
            "duplicate": duplicate_label(suggestion) if suggestion else None,
            "edit_form": edit_form,
            "audit_logs": logs,
        },
    )


def _edit_initial(suggestion):
    return {
        "category": suggestion.suggested_category,
        "priority": suggestion.suggested_priority,
        "summary": suggestion.suggested_summary,
        "response": suggestion.suggested_response,
    }





