from django import forms
from django.contrib.auth import get_user_model

from .activity import LABELS
from .models import Alliance

PLAYER_SORTS = {
    "points": ["-points", "name"],
    "rank": ["rank", "name"],
    "name": ["name"],
    "planets": ["-planet_count", "name"],
    "seen": ["-last_seen_at", "name"],
    "silent": ["name"],  # by the time without a gain, sorted in the view
}

STATUS_FILTER = [
    ("", "alle"),
    ("own", "eigene Allianz"),
    ("ally", "Bündnis"),
    ("nap", "Nichtangriffspakt"),
    ("war", "Krieg"),
    ("neutral", "neutral"),
    ("none", "ohne Allianz"),
]


class PlayerFilterForm(forms.Form):
    q = forms.CharField(label="Name", required=False, max_length=50)
    alliance = forms.ChoiceField(label="Allianz", required=False)
    status = forms.ChoiceField(label="Diplomatie", required=False, choices=STATUS_FILTER)
    galaxy = forms.IntegerField(label="Planeten in Galaxie", required=False, min_value=0)
    activity = forms.ChoiceField(label="Aktivität", required=False, choices=[("", "alle"), *LABELS.items()])
    sort = forms.ChoiceField(required=False, choices=[(key, key) for key in PLAYER_SORTS], widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tags = Alliance.objects.order_by("tag").values_list("tag", flat=True)
        self.fields["alliance"].choices = [("", "alle")] + [(tag, f"[{tag}]") for tag in tags]


class AllianceStatusForm(forms.ModelForm):
    class Meta:
        model = Alliance
        fields = ["status", "status_note"]


class ReservationForm(forms.Form):
    planet = forms.IntegerField(widget=forms.HiddenInput)
    user = forms.ModelChoiceField(label="Für", queryset=get_user_model().objects.none(), required=False)
    note = forms.CharField(label="Notiz", required=False, max_length=200)

    def __init__(self, *args, can_choose_user=False, **kwargs):
        super().__init__(*args, **kwargs)
        if can_choose_user:
            self.fields["user"].queryset = (
                get_user_model().objects.filter(is_active=True).exclude(role="guest").order_by("username")
            )
        else:
            del self.fields["user"]
