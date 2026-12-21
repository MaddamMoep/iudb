from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils import timezone

from .models import DEFAULT_GRAVITY_MAX, DEFAULT_GRAVITY_MIN, Absence, Invite, User


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ["username", "home_planet"]
        labels = {"username": "Spielname"}
        help_texts = {"username": "Genau so wie im Spiel. Damit meldest du dich auch hier an."}


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["home_planet", "play_style", "gravity_min", "gravity_max"]
        localized_fields = ["gravity_min", "gravity_max"]  # accept a decimal comma

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("gravity_min", "gravity_max"):
            self.fields[name].min_value = 0
            self.fields[name].widget.attrs.update(inputmode="decimal")

    def clean(self):
        cleaned = super().clean()
        low, high = cleaned.get("gravity_min"), cleaned.get("gravity_max")
        if "gravity_min" in cleaned and "gravity_max" in cleaned:
            low = DEFAULT_GRAVITY_MIN if low is None else low
            high = DEFAULT_GRAVITY_MAX if high is None else high
            if low > high:
                self.add_error("gravity_max", "Muss mindestens so groß sein wie „Gravitation ab“.")
        return cleaned

    def save(self, commit=True):
        if {"gravity_min", "gravity_max"} & set(self.changed_data):
            self.instance.gravity_updated_at = timezone.now()  # newer than any earlier Genetik page
        return super().save(commit)


class ApiTokenForm(forms.Form):
    name = forms.CharField(
        label="Name", max_length=50, initial="Userscript", help_text="Wofür der Schlüssel ist, z. B. „Userscript PC“."
    )


class InviteForm(forms.Form):
    note = forms.CharField(label="Für wen / Notiz", max_length=100, required=False)
    role = forms.ChoiceField(label="Rolle", choices=User.Role.choices, initial=User.Role.MEMBER)
    days = forms.IntegerField(label="Gültig (Tage)", min_value=1, max_value=30, initial=7)

    def __init__(self, *args, allow_admin=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not allow_admin:
            self.fields["role"].choices = [c for c in User.Role.choices if c[0] != User.Role.ADMIN]


class MemberEditForm(forms.ModelForm):
    """Full edit form for alliance admins."""

    class Meta:
        model = User
        fields = ["role", "game_rank", "is_active", "home_planet", "notes"]
        labels = {"is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user

    def clean(self):
        data = super().clean()
        if self.instance.pk == getattr(self.acting_user, "pk", None):
            if data.get("role") != User.Role.ADMIN or not data.get("is_active"):
                raise forms.ValidationError("Du kannst dir selbst nicht die Admin-Rechte entziehen.")
        if self.instance.role == User.Role.ADMIN and (data.get("role") != User.Role.ADMIN or not data.get("is_active")):
            remaining = User.objects.filter(role=User.Role.ADMIN, is_active=True).exclude(pk=self.instance.pk)
            if not remaining.exists():
                raise forms.ValidationError("Es muss mindestens ein aktiver Admin bleiben.")
        return data


class LeaderMemberEditForm(forms.ModelForm):
    """Edit form for HP/HC: no admin role, only ranks below their own, no admin notes."""

    class Meta:
        model = User
        fields = ["role", "game_rank", "is_active", "home_planet"]
        labels = {"is_active": "Konto aktiv"}

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [c for c in User.Role.choices if c[0] != User.Role.ADMIN]
        allowed = [
            (value, label)
            for value, label in User.GameRank.choices
            if User(game_rank=value).rank_level < acting_user.rank_level
        ]
        self.fields["game_rank"].choices = [("", "–")] + allowed


__all__ = ["RegisterForm", "ProfileForm", "InviteForm", "MemberEditForm", "LeaderMemberEditForm", "Invite"]


class AbsenceForm(forms.ModelForm):
    """Members enter their own absence; managers (admins, HP, HC) may pick another member."""

    class Meta:
        model = Absence
        fields = ["user", "start", "end", "note"]
        widgets = {
            "start": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, acting_user, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        if acting_user.can_manage_members:
            self.fields["user"].queryset = User.objects.filter(is_active=True).order_by("username")
            self.fields["user"].initial = acting_user.pk
        else:
            del self.fields["user"]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start"), cleaned.get("end")
        if start and end:
            if end < start:
                self.add_error("end", "Muss am oder nach dem ersten Tag liegen.")
            elif end < timezone.localdate():
                self.add_error("end", "Liegt in der Vergangenheit.")
        return cleaned

    def save(self, commit=True):
        if "user" not in self.fields:
            self.instance.user = self.acting_user
        self.instance.created_by = self.acting_user
        return super().save(commit)
