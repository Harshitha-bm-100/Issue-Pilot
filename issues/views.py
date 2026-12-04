from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from .forms import IssueForm, update_IssueForm
from django.contrib.auth.decorators import login_required
from .models import Issue
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger


# Create your views here.
def home(request):
    return HttpResponse("IssuePilot")

@login_required
def report_issue(request):
    if request.method == 'POST':
        form = IssueForm(request.POST)
        if form.is_valid():
            issue = form.save()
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
    if request.method == 'POST':
        form = update_IssueForm(request.POST, instance=issue)
        if form.is_valid():
            form.save()
            return redirect('issue_list')
    else:

        form = update_IssueForm(instance=issue)
    return render(request, "issues/issue_detail.html", {'issue': issue, 'form': form})





