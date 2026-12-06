from rest_framework.permissions import BasePermission


class IsStaffUser(BasePermission):
    """Review and issue edits are for staff. Everyone else gets 403."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)
