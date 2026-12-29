"""Admins act for another member ("Als … handeln").

The session stays the admin's and only remembers the member. The middleware makes the member
``request.user`` for the views, so everything happens with the member's rights and in the
member's name, and keeps the admin in ``request.acting_admin`` for the audit log.

Starting and ending rotates the CSRF token: a form opened before in another tab is refused
instead of being stored for the wrong member.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.contrib import messages
from django.http import HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect
from django.utils import timezone

from .models import AuditEvent, User

SESSION_KEY = "iudb_acting"
DURATION = timedelta(hours=1)
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# The member's own secrets and consents, by URL name; the Django admin (namespace) as well.
BLOCKED = {
    "password_change",
    "password_reset_create",
    "token_create",
    "token_revoke",
    "oauth_authorize",
    "oauth_grant_revoke",
    "acting_start",
}


def can_act_for(admin: User, member: User) -> bool:
    """Admins may act for active members; not for other admins, guests or themselves."""
    return (
        admin.is_alliance_admin
        and member.pk != admin.pk
        and member.is_active
        and member.role == User.Role.MEMBER
        and not member.is_superuser
    )


def start(request, member: User) -> None:
    until = timezone.now() + DURATION
    request.session[SESSION_KEY] = {"member": member.pk, "until": int(until.timestamp())}
    rotate_token(request)
    admin = request.user
    AuditEvent.log(
        request, "acting.started", f"{admin.username} handelt für {member.username}", user=member, acting_admin=admin
    )


def stop(request, admin: User, member: User | None, why: str = "") -> None:
    request.session.pop(SESSION_KEY, None)
    rotate_token(request)
    message = f"{admin.username} handelt nicht mehr für {member.username if member else '?'}{why}"
    AuditEvent.log(request, "acting.ended", message, user=member, acting_admin=admin)


class ActingMiddleware:
    """After the authentication and messages middleware, before ``LoginRequiredMiddleware``."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.acting_admin = None
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # Views without a login use their own token, or belong to the admin's own game tab (bookmarklet).
        if not getattr(view_func, "login_required", True) or not request.user.is_authenticated:
            return None
        acting = request.session.get(SESSION_KEY)
        if not acting:
            return None
        admin = request.user
        member = User.objects.filter(pk=acting["member"]).first()
        expired = timezone.now().timestamp() >= acting["until"]
        if expired or member is None or not can_act_for(admin, member):
            stop(request, admin, member, " (Zeit abgelaufen)" if expired else " (nicht mehr erlaubt)")
            name = member.username if member else "das Mitglied"
            if request.method in SAFE_METHODS:
                messages.info(request, f"Du handelst nicht mehr für {name}.")
                return None
            # never carry out for the admin what was meant for the member
            messages.error(request, f"Du handelst nicht mehr für {name}. Die letzte Eingabe wurde nicht gespeichert.")
            return _to_start(request)
        match = request.resolver_match
        if match.url_name in BLOCKED or "admin" in match.namespaces:
            messages.error(request, "Das geht nicht, solange du für ein anderes Mitglied handelst.")
            return _to_start(request)
        request.user, request.acting_admin = member, admin
        request.acting_until = datetime.fromtimestamp(acting["until"], UTC)
        return None


def _to_start(request):
    response = redirect("home")
    if request.headers.get("HX-Request"):  # htmx would put the start page into a part of the page
        return HttpResponse(headers={"HX-Redirect": response.url})
    return response
