from axes.utils import reset as reset_lockout
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.forms import SetPasswordForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.models import SiteSettings
from ingest.capture import SCRIPT_VERSION

from . import acting
from .forms import (
    AbsenceForm,
    ApiTokenForm,
    InviteForm,
    LeaderMemberEditForm,
    MemberEditForm,
    ProfileForm,
    RegisterForm,
)
from .models import Absence, ApiToken, AuditEvent, Invite, PasswordResetLink, User
from .permissions import admin_required, manager_required, submit_required

RANK_ORDER = {User.GameRank.HP: 0, User.GameRank.HC: 1, User.GameRank.MEMBER: 2, "": 3}


@login_not_required
def register(request, token):
    invite = Invite.find_valid(token)
    if invite is None:
        return render(request, "accounts/invite_invalid.html", status=410)
    if request.user.is_authenticated:
        messages.info(request, "Du bist bereits angemeldet.")
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            invite = Invite.objects.select_for_update().get(pk=invite.pk)
            if not invite.is_valid:
                return render(request, "accounts/invite_invalid.html", status=410)
            user = form.save(commit=False)
            user.role = invite.role
            user.save()
            invite.used_by = user
            invite.used_at = timezone.now()
            invite.save(update_fields=["used_by", "used_at"])
        AuditEvent.log(request, "account.registered", f"{user.username} hat sich registriert", user=user)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Willkommen, {user.username}!")
        return redirect("home")
    return render(request, "accounts/register.html", {"form": form, "invite": invite})


def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profil gespeichert.")
        return redirect("profile")
    return _render_profile(request, form=form)


def _render_profile(request, *, form=None, token_form=None, new_token=""):
    site = SiteSettings.load()
    context = {
        "form": form or ProfileForm(instance=request.user),
        "token_form": token_form or ApiTokenForm(),
        "tokens": request.user.api_tokens.filter(revoked=False) if request.user.can_submit else [],
        "new_token": new_token,
        "allow_userscript": site.allow_userscript,
        "mcp_url": request.build_absolute_uri(reverse("mcp")) if site.allow_mcp else "",
        "mcp_write": site.allow_mcp_write,
        # connected assistants (OAuth, app mcp) through the reverse relation, without importing mcp
        "grants": request.user.oauth_grants.filter(revoked=False).select_related("client")
        if request.user.can_submit
        else [],
    }
    return render(request, "accounts/profile.html", context)


@submit_required
@require_POST
def token_create(request):
    """Create a personal access token. It is shown once, on this response, and never stored in plain."""
    form = ApiTokenForm(request.POST)
    if request.user.api_tokens.filter(revoked=False).count() >= ApiToken.MAX_PER_USER:
        form.add_error(None, f"Höchstens {ApiToken.MAX_PER_USER} Zugangsschlüssel. Bitte erst einen widerrufen.")
    if not form.is_valid():
        return _render_profile(request, token_form=form)
    token, plain = ApiToken.create(user=request.user, name=form.cleaned_data["name"])
    AuditEvent.log(request, "token.created", f"Zugangsschlüssel „{token.name}“ erstellt")
    return _render_profile(request, new_token=plain)


@submit_required
@require_POST
def token_revoke(request, pk):
    token = get_object_or_404(ApiToken, pk=pk, user=request.user, revoked=False)
    token.revoked = True
    token.save(update_fields=["revoked"])
    AuditEvent.log(request, "token.revoked", f"Zugangsschlüssel „{token.name}“ widerrufen")
    messages.success(request, f"Zugangsschlüssel „{token.name}“ widerrufen.")
    return redirect("profile")


def member_list(request):
    members = list(User.objects.all())
    if not request.user.can_manage_members:
        members = [m for m in members if m.is_active]
    members.sort(key=lambda m: (not m.is_active, RANK_ORDER.get(m.game_rank, 3), m.username.lower()))
    # Absences tell when a member is open to attack: members see them, guests do not.
    show_absences = request.user.can_submit
    absences: dict[int, Absence] = {}
    if show_absences:
        for absence in Absence.objects.not_over().order_by("start"):
            absences.setdefault(absence.user_id, absence)  # the next or current one per member
    show_scripts = request.user.can_submit and SiteSettings.load().allow_userscript
    scripts: dict[int, ApiToken] = {}
    if show_scripts:
        used = ApiToken.objects.filter(revoked=False, last_capture_at__isnull=False)
        for token in used.order_by("last_capture_at"):
            scripts[token.user_id] = token  # the token that delivered last wins
    today = timezone.localdate()
    for member in members:
        member.can_act_for = request.acting_admin is None and acting.can_act_for(request.user, member)
        member.editable = request.user.can_edit_member(member)
        member.absence = absences.get(member.pk)
        member.script = scripts.get(member.pk)
        member.absent_now = bool(member.absence and member.absence.is_current(today))
    context = {
        "members": members,
        "show_absences": show_absences,
        "show_scripts": show_scripts,
        "script_version": SCRIPT_VERSION,
    }
    return render(request, "accounts/member_list.html", context)


@submit_required
def absence_list(request):
    """Current and upcoming absences of all members, and the form to add one."""
    form = AbsenceForm(request.POST or None, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        absence = form.save()
        if absence.user_id != request.user.pk:
            AuditEvent.log(request, "absence.created", f"Abwesenheit für {absence.user} eingetragen: {absence}"[:250])
        messages.success(request, f"Abwesenheit eingetragen: {absence.start:%d.%m.} bis {absence.end:%d.%m.%Y}.")
        return redirect("absence_list")
    today = timezone.localdate()
    absences = list(Absence.objects.not_over(today).filter(user__is_active=True).select_related("user", "created_by"))
    for absence in absences:
        absence.deletable = absence.can_delete(request.user)
        absence.current = absence.is_current(today)
    return render(request, "accounts/absence_list.html", {"form": form, "absences": absences})


@submit_required
@require_POST
def absence_delete(request, pk):
    absence = get_object_or_404(Absence.objects.select_related("user"), pk=pk)
    if not absence.can_delete(request.user):
        raise PermissionDenied("Diese Abwesenheit darfst du nicht löschen.")
    if absence.user_id != request.user.pk:
        AuditEvent.log(request, "absence.deleted", f"Abwesenheit von {absence.user} gelöscht: {absence}"[:250])
    absence.delete()
    messages.success(request, "Abwesenheit gelöscht.")
    return redirect("absence_list")


@admin_required
@require_POST
def acting_start(request, pk):
    member = get_object_or_404(User, pk=pk)
    if not acting.can_act_for(request.user, member):
        raise PermissionDenied("Für dieses Konto kannst du nicht handeln.")
    acting.start(request, member)
    messages.success(request, f"Du handelst jetzt für {member.username}.")
    return redirect("home")


@require_POST
def acting_stop(request):
    """Back to the admin's own account."""
    if request.acting_admin is not None:
        acting.stop(request, request.acting_admin, request.user)
        messages.success(request, f"Du bist wieder {request.acting_admin.username}.")
    return redirect("member_list")


@admin_required
@require_POST
def password_reset_create(request, pk):
    """A one-time link for a member who forgot the password; shown once to the admin."""
    member = get_object_or_404(User, pk=pk, is_active=True)
    if not request.user.can_reset_password_of(member):
        raise PermissionDenied("Links für Superuser kann nur ein Superuser erstellen.")
    link, token = PasswordResetLink.create(user=member, created_by=request.user)
    url = request.build_absolute_uri(reverse("password_reset", args=[token]))
    AuditEvent.log(request, "password_reset.created", f"Link zum Zurücksetzen des Passworts für {member.username}")
    return render(request, "accounts/password_reset_link.html", {"member": member, "link": link, "url": url})


@login_not_required
def password_reset(request, token):
    """Set a new password with a link from an admin. The link works once."""
    link = PasswordResetLink.find_valid(token)
    if link is None:
        return render(request, "accounts/password_reset_invalid.html", status=410)
    form = SetPasswordForm(link.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            link = PasswordResetLink.objects.select_for_update().select_related("user").get(pk=link.pk)
            if not link.is_valid:
                return render(request, "accounts/password_reset_invalid.html", status=410)
            form.save()  # a new password hash ends the member's other sessions
            link.used_at = timezone.now()
            link.save(update_fields=["used_at"])
        reset_lockout(username=link.user.username)
        AuditEvent.log(
            request, "password_reset.used", f"{link.user.username} hat ein neues Passwort gesetzt", user=link.user
        )
        messages.success(request, "Neues Passwort gespeichert. Du kannst dich jetzt anmelden.")
        return redirect("login")
    return render(request, "accounts/password_reset.html", {"form": form, "member": link.user, "link": link})


@manager_required
def member_edit(request, pk):
    member = get_object_or_404(User, pk=pk)
    if not request.user.can_edit_member(member):
        raise PermissionDenied("Diesen Eintrag darfst du nicht bearbeiten.")
    form_class = MemberEditForm if request.user.is_alliance_admin else LeaderMemberEditForm
    form = form_class(request.POST or None, instance=member, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        changed = {field: form.cleaned_data[field] for field in form.changed_data if field != "notes"}
        member = form.save(commit=False)
        if "game_rank" in form.changed_data:
            member.game_rank_updated_at = timezone.now()
        member.save()
        if changed:
            AuditEvent.log(request, "member.changed", f"{member.username} geändert", data=changed)
        messages.success(request, f"{member.username} gespeichert.")
        return redirect("member_list")
    return render(
        request,
        "accounts/member_edit.html",
        {"form": form, "member": member, "can_reset_password": request.user.can_reset_password_of(member)},
    )


@manager_required
def invite_list(request):
    allow_admin = request.user.is_alliance_admin
    form = InviteForm(request.POST or None, allow_admin=allow_admin)
    new_link = None
    if request.method == "POST" and form.is_valid():
        invite, token = Invite.create(
            created_by=request.user,
            role=form.cleaned_data["role"],
            note=form.cleaned_data["note"],
            days=form.cleaned_data["days"],
        )
        new_link = request.build_absolute_uri(reverse("register", args=[token]))
        AuditEvent.log(request, "invite.created", f"Einladung erstellt: {invite}")
        form = InviteForm(allow_admin=allow_admin)
    invites = Invite.objects.select_related("created_by", "used_by")[:100]
    return render(request, "accounts/invite_list.html", {"form": form, "invites": invites, "new_link": new_link})


@manager_required
@require_POST
def invite_revoke(request, pk):
    invite = get_object_or_404(Invite, pk=pk)
    if invite.role == User.Role.ADMIN and not request.user.is_alliance_admin:
        raise PermissionDenied("Admin-Einladungen kann nur ein Admin widerrufen.")
    if invite.is_valid:
        invite.revoked = True
        invite.save(update_fields=["revoked"])
        AuditEvent.log(request, "invite.revoked", f"Einladung widerrufen: {invite}")
        messages.success(request, "Einladung widerrufen.")
    return redirect("invite_list")


@admin_required
def audit_log(request):
    events = AuditEvent.objects.select_related("user", "acting_admin")[:300]
    return render(request, "accounts/audit_log.html", {"events": events})
