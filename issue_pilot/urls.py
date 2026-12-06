"""
URL configuration for issue_pilot project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from issues import views
from django.contrib.auth import views as auth_views #gives acess to djangos existing login view

urlpatterns = [
    path('admin/', admin.site.urls),
    path("", views.home),
    path('issues/report/', views.report_issue, name='report_issue'),
    path('issues/thanks/<int:pk>/', views.issue_thanks),
    path('login/', auth_views.LoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('issues/list/', views.issue_list, name='issue_list'),
    path('issues/mine/', views.issue_mine, name='issue_mine'),
    path('issues/<int:pk>/', views.issue_detail, name='issue_detail'),
]
