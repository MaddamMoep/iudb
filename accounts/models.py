import hashlib
import logging
import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from core.logfmt import logfmt
from core.net import client_ip

audit_log = logging.getLogger("iudb.audit")

# Colonizable gravity every player starts with ("Zulässige Kolonisationsgravitation: 0,5 g – 2 g").
# Genetic traits widen it; an empty profile field means this game default.
DEFAULT_GRAVITY_MIN = 0.5
DEFAULT_GRAVITY_MAX = 2.0


class User(AbstractUser):
    """Alliance member. The username is the in-game name."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        MEMBER = "member", "Mitglied"
        GUEST = "guest", "Gast (nur lesen)"

    class PlayStyle(models.TextChoices):
        BUDDLER = "buddler", "Buddler"
        CHEMIEBUDDLER = "chemiebuddler", "Chemie-Buddler"
        EISENBUDDLER = "eisenbuddler", "Eisen-Buddler"
        EISWASSERBUDDLER = "eiswasserbuddler", "Eis-Wasser-Buddler"
        FLEETER = "fleeter", "Fleeter"
        FORSCHER = "forscher", "Forscher"
        HAENDLER = "haendler", "Händler"
        MONARCH = "monarch", "Monarch"
        WANDLER = "wandler", "Wandler"

    class GameRank(models.TextChoices):
        HP = "hp", "HP"
        HC = "hc", "HC"
        MEMBER = "member", "Mitglied"

    role = models.CharField("Rolle", max_length=10, choices=Role.choices, default=Role.MEMBER)
    game_rank = models.CharField(
        "Rang im Spiel",
        max_length=10,
        choices=GameRank.choices,
        blank=True,
        help_text="HP und HC dürfen Mitglieder einladen und verwalten.",
    )
    game_rank_updated_at = models.DateTimeField(null=True, blank=True, editable=False)
    home_planet = models.CharField("Heimatplanet", max_length=20, blank=True, help_text="Koordinaten, z. B. 3:42:3")
    play_style = models.CharField(
        "Spielstil",
        max_length=20,
        choices=PlayStyle.choices,
        blank=True,
        help_text="Wird in der Mitgliederliste angezeigt.",
    )
    gravity_min = models.FloatField("Gravitation ab", null=True, blank=True, help_text="Leer: Spielstandard 0,5 g")
    gravity_max = models.FloatField("Gravitation bis", null=True, blank=True, help_text="Leer: Spielstandard 2 g")
    gravity_updated_at = models.DateTimeField(null=True, blank=True, editable=False)
    notes = models.TextField("Notizen (nur für Admins)", blank=True)

    REQUIRED_FIELDS = []

    @property
    def gravity_range(self) -> tuple[float, float]:
        """Colonizable gravity (min, max); empty fields fall back to the game default."""
        low = DEFAULT_GRAVITY_MIN if self.gravity_min is None else self.gravity_min
        high = DEFAULT_GRAVITY_MAX if self.gravity_max is None else self.gravity_max
        return low, high

    class Meta:
        verbose_name = "Mitglied"
        verbose_name_plural = "Mitglieder"
        ordering = ["username"]

    def save(self, *args, **kwargs):
        # Alliance admins may also use the technical Django admin.
        if self.is_superuser:
            self.role = self.Role.ADMIN
        self.is_staff = self.role == self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def is_alliance_admin(self):
        return self.is_active and (self.is_superuser or self.role == self.Role.ADMIN)

    @property
    def rank_level(self) -> int:
        """Leadership level from the in-game rank: HP 2, HC 1, otherwise 0."""
        return {self.GameRank.HP: 2, self.GameRank.HC: 1}.get(self.game_rank, 0)

    @property
    def can_manage_members(self):
        """May invite and manage members: alliance admins, and HP/HC with role member."""
        if not self.is_active:
            return False
        return self.is_alliance_admin or (self.role == self.Role.MEMBER and self.rank_level > 0)

    def can_edit_member(self, other: "User") -> bool:
        """Admins edit everyone. HP/HC edit non-admins of a lower rank (HP edits HC, HC edits members)."""
        if self.is_alliance_admin:
            return True
        if not self.can_manage_members or other.pk == self.pk:
            return False
        return other.role != self.Role.ADMIN and not other.is_superuser and other.rank_level < self.rank_level

    def can_reset_password_of(self, other: "User") -> bool:
        """Admins create password links for active accounts, but only superusers for superusers:
        whoever has the link can take over the account and its rights in the Django admin."""
        return self.is_alliance_admin and other.is_active and (self.is_superuser or not other.is_superuser)

    def set_game_rank(self, rank: str, when=None) -> bool:
        """Set the in-game rank and remember when; returns True if it changed."""
        self.game_rank_updated_at = when or timezone.now()
        if self.game_rank == rank:
            return False
        self.game_rank = rank
        return True

    @property
    def can_see_economy(self):
        """May see production, stocks and transfers: everyone except guests, unless the site allows it."""
        if not self.is_active:
            return False
        if self.role != self.Role.GUEST:
            return True
        from core.models import SiteSettings

        return SiteSettings.load().guests_see_economy

    @property
    def can_submit(self):
        """May submit pastes (everyone except guests)."""
        return self.is_active and self.role in (self.Role.ADMIN, self.Role.MEMBER)


class AbsenceQuerySet(models.QuerySet):
    def not_over(self, today=None):
        """Current and upcoming absences: past ones drop out."""
        return self.filter(end__gte=today or timezone.localdate())


class Absence(models.Model):
    """A member's planned absence ("abwesend vom … bis …"), entered by the member or by a manager."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="absences", verbose_name="Mitglied")
    start = models.DateField("Von")
    end = models.DateField("Bis", help_text="Letzter Tag der Abwesenheit.")
    note = models.CharField(
        "Notiz", max_length=200, blank=True, help_text="Optional, z. B. „nur am Handy“ oder „Urlaub“."
    )
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Eingetragen von"
    )
    created_at = models.DateTimeField("Eingetragen", auto_now_add=True)

    objects = AbsenceQuerySet.as_manager()

    class Meta:
        verbose_name = "Abwesenheit"
        verbose_name_plural = "Abwesenheiten"
        ordering = ["start", "end", "pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gte=models.F("start")), name="absence_end_after_start")
        ]

    def __str__(self):
        return f"{self.user}: {self.start:%d.%m.%Y} – {self.end:%d.%m.%Y}"

    def is_current(self, today=None) -> bool:
        today = today or timezone.localdate()
        return self.start <= today <= self.end

    def can_delete(self, user) -> bool:
        """The member themselves and managers (admins, HP, HC) may remove an absence."""
        return user.can_submit and (user.pk == self.user_id or user.can_manage_members)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class PasswordResetLink(models.Model):
    """Link an admin creates for a member who forgot the password. Only the token hash is stored;
    the link is shown once, expires and works once."""

    HOURS = 24

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_reset_links")
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField("Gültig bis")
    used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField("Widerrufen", default=False)

    class Meta:
        verbose_name = "Link zum Zurücksetzen des Passworts"
        verbose_name_plural = "Links zum Zurücksetzen des Passworts"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Passwort-Link für {self.user}"

    @classmethod
    def create(cls, *, user, created_by, hours=HOURS):
        """A new link; open older links of the same member stop working."""
        cls.objects.filter(user=user, used_at__isnull=True, revoked=False).update(revoked=True)
        token = secrets.token_urlsafe(32)
        link = cls.objects.create(
            token_hash=_hash_token(token),
            user=user,
            created_by=created_by,
            expires_at=timezone.now() + timedelta(hours=hours),
        )
        return link, token

    @classmethod
    def find_valid(cls, token):
        link = cls.objects.select_related("user").filter(token_hash=_hash_token(token)).first()
        return link if link and link.is_valid else None

    @property
    def is_valid(self):
        return not self.revoked and self.used_at is None and self.expires_at > timezone.now() and self.user.is_active


class Invite(models.Model):
    """Invite link. Only the token hash is stored; the link is shown once."""

    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    role = models.CharField("Rolle", max_length=10, choices=User.Role.choices, default=User.Role.MEMBER)
    note = models.CharField("Für wen / Notiz", max_length=100, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField("Gültig bis")
    used_by = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="invite")
    used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField("Widerrufen", default=False)

    class Meta:
        verbose_name = "Einladung"
        verbose_name_plural = "Einladungen"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Einladung {self.note or self.pk} ({self.get_role_display()})"

    @classmethod
    def create(cls, *, created_by, role=User.Role.MEMBER, note="", days=7):
        token = secrets.token_urlsafe(32)
        invite = cls.objects.create(
            token_hash=_hash_token(token),
            role=role,
            note=note,
            created_by=created_by,
            expires_at=timezone.now() + timedelta(days=days),
        )
        return invite, token

    @classmethod
    def find_valid(cls, token):
        invite = cls.objects.filter(token_hash=_hash_token(token)).first()
        if invite and invite.is_valid:
            return invite
        return None

    @property
    def is_valid(self):
        return not self.revoked and self.used_by_id is None and self.expires_at > timezone.now()

    @property
    def status(self):
        if self.used_by_id:
            return "benutzt"
        if self.revoked:
            return "widerrufen"
        if self.expires_at <= timezone.now():
            return "abgelaufen"
        return "offen"


class ApiToken(models.Model):
    """Personal access token of a member, e.g. for the userscript. Only the hash is stored;
    the token itself is shown once when it is created."""

    PREFIX = "iudb_"
    MAX_PER_USER = 5

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="api_tokens", verbose_name="Mitglied")
    name = models.CharField("Name", max_length=50, help_text="Wofür der Schlüssel ist, z. B. „Userscript PC“.")
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField("Erstellt", auto_now_add=True)
    last_used_at = models.DateTimeField("Zuletzt benutzt", null=True, blank=True)
    last_capture_at = models.DateTimeField(
        "Zuletzt per Userscript",
        null=True,
        blank=True,
        help_text="Letzte angenommene Spielseite des Userscripts (auch schon bekannte); für das Monitoring.",
    )
    script_version = models.CharField(
        "Userscript-Version",
        max_length=20,
        blank=True,
        help_text="Version des Userscripts bei der letzten Spielseite; leer: 1.6.1 oder älter.",
    )
    revoked = models.BooleanField("Widerrufen", default=False)

    class Meta:
        verbose_name = "Zugangsschlüssel"
        verbose_name_plural = "Zugangsschlüssel"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.user})"

    @classmethod
    def create(cls, *, user, name):
        token = cls.PREFIX + secrets.token_urlsafe(32)
        return cls.objects.create(user=user, name=name, token_hash=_hash_token(token)), token

    @classmethod
    def find_valid(cls, token: str):
        """The active token for this value, or None (revoked, unknown, or its member may not submit)."""
        if not token or not token.startswith(cls.PREFIX):
            return None
        found = cls.objects.select_related("user").filter(token_hash=_hash_token(token), revoked=False).first()
        if found is None or not found.user.can_submit:
            return None
        return found

    @classmethod
    def from_request(cls, request):
        """The active token sent as ``Authorization: Bearer iudb_…``, or None."""
        scheme, _, value = request.headers.get("Authorization", "").partition(" ")
        return cls.find_valid(value.strip()) if scheme.lower() == "bearer" else None

    def touch(self):
        """Note the use, at most every five minutes, so busy tokens do not write on every request."""
        now = timezone.now()
        if self.last_used_at is None or now - self.last_used_at > timedelta(minutes=5):
            self.last_used_at = now
            self.save(update_fields=["last_used_at"])

    def touch_capture(self, version: str = ""):
        """Note a game page the userscript delivered and the script's version, at most every five
        minutes like ``touch``; another version is noted at once."""
        now = timezone.now()
        if (
            self.last_capture_at is None
            or now - self.last_capture_at > timedelta(minutes=5)
            or self.script_version != version
        ):
            self.last_capture_at = now
            self.script_version = version
            self.save(update_fields=["last_capture_at", "script_version"])


class AuditEvent(models.Model):
    """Who did what and when (invites, roles, pastes, settings)."""

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    acting_admin = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Durch Admin"
    )
    action = models.CharField(max_length=50, db_index=True)
    message = models.CharField(max_length=250)
    ip_address = models.CharField(max_length=45, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Protokolleintrag"
        verbose_name_plural = "Protokoll"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} {self.action}"

    @classmethod
    def log(cls, request, action, message, data=None, user=None, acting_admin=None):
        """``acting_admin`` is filled in when an admin acts for the member (``accounts/acting.py``)."""
        if user is None and request is not None and request.user.is_authenticated:
            user = request.user
        if acting_admin is None and user is not None and user == getattr(request, "user", None):
            acting_admin = getattr(request, "acting_admin", None)
        safe_data = {k: str(v) for k, v in (data or {}).items()}
        event = cls.objects.create(
            user=user,
            acting_admin=acting_admin,
            action=action,
            message=message[:250],
            ip_address=client_ip(request) if request is not None else "",
            data=safe_data,
        )
        log_audit(
            action,
            user=user.username if user else "",
            ip=event.ip_address,
            msg=event.message,
            by=acting_admin.username if acting_admin else "",
        )
        return event


def log_audit(action, *, user="", ip="", msg="", by=""):
    """Write one logfmt line per security-relevant event for log collectors.

    Format: ``iudb-audit action=account.login user=Name ip=203.0.113.5 msg="..."``. ``action``
    comes from code constants; user names and messages are quoted and escaped, so they cannot
    add fields or lines.
    """
    acting = {"by": by} if by else {}  # the admin who acts for the user
    audit_log.info(logfmt("iudb-audit", action=action, user=user, **acting, ip=ip, msg=msg))
