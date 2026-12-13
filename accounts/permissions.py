from rest_framework.permissions import BasePermission


class HasBusinessPermission(BasePermission):
    """Каждый метод бизнес-API требует явно указанного права Django."""

    def has_permission(self, request, view):
        method = 'GET' if request.method == 'HEAD' else request.method
        permission = getattr(view, 'required_permissions', {}).get(method)
        return bool(permission and request.user.has_perm(permission))
