from django.urls import include, path
from rest_framework.authtoken.views import obtain_auth_token
from rest_framework.routers import DefaultRouter

from issues.api import IssueViewSet, SuggestionViewSet

router = DefaultRouter()
router.register("issues", IssueViewSet, basename="issue")
router.register("suggestions", SuggestionViewSet, basename="suggestion")

urlpatterns = [
    path("auth/token/", obtain_auth_token),
    path("", include(router.urls)),
]
