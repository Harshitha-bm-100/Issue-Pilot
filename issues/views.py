from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from .forms import IssueForm, update_IssueForm
from .models import Issue
from .services.triage import generate_suggestion

User = get_user_model()

# Urgent first, then the oldest ticket inside that priority. The stored
# codes (U, H, M, L) do not sort that way on their own.
PRIORITY_ORDER = Case(
    When(priority=Issue.Priority.URGENT, then=Value(0)),
    When(priority=Issue.Priority.HIGH, then=Value(1)),
    When(priority=Issue.Priority.MED, then=Value(2)),
    When(priority=Issue.Priority.LOW, then=Value(3)),
    default=Value(4),
    output_field=IntegerField(),
)


def home(request):
    return render(request, "issues/home.html")

@login_required
def report_issue(request):
    if request.method == 'POST':
        form = IssueForm(request.POST)
        if form.is_valid():
            issue = form.save(commit=False)
            issue.reporter = request.user
            issue.save()
            return redirect(issue_thanks, pk=issue.pk)
    else:
        form = IssueForm(initial={
            "reporter_name": request.user.get_full_name() or request.user.username,
            "reporter_email": request.user.email,
        })
    return render(request, "issues/report_issue.html", {"form": form})

@login_required
def issue_thanks(request, pk):
    issue = _issue_for_user(request, pk)
    return render(request, "issues/thanks.html", {"issue": issue})

@login_required
def issue_list(request):
    # One queue for staff. A reporter who opens this URL goes to their own list.
    if not request.user.is_staff:
        return redirect("issue_mine")

    # select_related loads the assignee in the same query as the issues.
    issues = Issue.objects.select_related("assigned_to").order_by(PRIORITY_ORDER, "created_at")

    status = request.GET.get("status")
    if status:
        issues = issues.filter(status=status)

    priority = request.GET.get("priority")
    if priority:
        issues = issues.filter(priority=priority)

    category = request.GET.get("category")
    if category:
        issues = issues.filter(category=category)

    assignee = request.GET.get("assignee") or ""
    if assignee == "unassigned":
        issues = issues.filter(assigned_to__isnull=True)
    elif assignee.isdigit():
        issues = issues.filter(assigned_to_id=assignee)

    query = request.GET.get("q", "").strip()
    if query:
        issues = issues.filter(
            Q(issue_title__icontains=query) | Q(issue_description__icontains=query)
        )

    page_obj = Paginator(issues, 10).get_page(request.GET.get("page"))
    return render(request, "issues/issue_list.html", {
        "page_obj": page_obj,
        "query": query,
        "status": status or "",
        "priority": priority or "",
        "category": category or "",
        "assignee": assignee or "",
        "statuses": Issue.Status.choices,
        "priorities": Issue.Priority.choices,
        "categories": Issue.Category.choices,
        "staff_users": User.objects.filter(is_staff=True).order_by("username"),
    })


@login_required
def issue_mine(request):
    issues = (
        Issue.objects.filter(reporter=request.user)
        .select_related("assigned_to")
        .order_by(PRIORITY_ORDER, "created_at")
    )
    return render(request, "issues/issue_mine.html", {"issues": issues})


def _issue_for_user(request, pk):
    # Staff can open any ticket. A reporter can open only one they filed.
    issue = get_object_or_404(Issue.objects.select_related("assigned_to", "reporter"), pk=pk)
    if request.user.is_staff or issue.reporter_id == request.user.id:
        return issue
    raise Http404


@login_required
def issue_detail(request, pk):
    issue = _issue_for_user(request, pk)
    if request.method == 'POST':
        if not request.user.is_staff:
            return HttpResponseForbidden("Only staff can edit an issue.")
        form = update_IssueForm(request.POST, instance=issue)
        if form.is_valid():
            form.save()
            return redirect('issue_list')
    else:
        form = update_IssueForm(instance=issue)
    return render(request, "issues/issue_detail.html", {'issue': issue, 'form': form})

@login_required
def issue_suggestions(request, pk):
    issue = _issue_for_user(request, pk)
    suggestions = generate_suggestion(issue)
    return render(request, "issues/issue_suggestions.html", {'suggestions': suggestions})



