from django import forms
from django.utils import timezone

from ingest.parsers.util import parse_coords

from .models import Attack, Strike, Wave


class ReachForm(forms.Form):
    target = forms.CharField(
        label="Zielplanet", max_length=20, widget=forms.TextInput(attrs={"placeholder": "z. B. 3:42:3"})
    )
    arrive_by = forms.DateTimeField(
        label="Ankunft spätestens (leer: egal)",
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )

    def clean_target(self):
        coords = parse_coords(self.cleaned_data["target"])
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return coords


class AttackForm(forms.ModelForm):
    target = forms.CharField(
        label="Angegriffener Planet", max_length=20, widget=forms.TextInput(attrs={"placeholder": "z. B. 3:42:3"})
    )

    class Meta:
        model = Attack
        fields = ["target", "arrival_at", "attacker", "note", "is_drill"]
        labels = {
            "arrival_at": "Ankunft des Angriffs",
            "attacker": "Angreifer (falls bekannt)",
            "is_drill": "Nur eine Übung",
        }
        widgets = {
            "arrival_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "note": forms.TextInput(attrs={"placeholder": "z. B. gemeldete Schiffe, Treffpunkt im Chat"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["target"].initial = self.instance.coords

    def clean_target(self):
        coords = parse_coords(self.cleaned_data["target"])
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return coords

    def clean_arrival_at(self):
        arrival_at = self.cleaned_data["arrival_at"]
        if arrival_at <= timezone.now():
            raise forms.ValidationError("Die Ankunft muss in der Zukunft liegen.")
        return arrival_at

    def save(self, commit=True):
        self.instance.galaxy, self.instance.system, self.instance.position = self.cleaned_data["target"]
        return super().save(commit)


class PledgeForm(forms.Form):
    origin = forms.CharField(max_length=20)
    ship = forms.CharField(max_length=150)
    count = forms.IntegerField(min_value=0, max_value=1_000_000)


ARRIVAL_WIDGET = {"attrs": {"type": "datetime-local"}, "format": "%Y-%m-%dT%H:%M"}


class WaveForm(forms.ModelForm):
    class Meta:
        model = Wave
        fields = ["name", "arrival_at"]
        widgets = {"arrival_at": forms.DateTimeInput(**ARRIVAL_WIDGET)}

    def clean_arrival_at(self):
        arrival_at = self.cleaned_data["arrival_at"]
        if arrival_at <= timezone.now():
            raise forms.ValidationError("Die Ankunft muss in der Zukunft liegen.")
        return arrival_at


class StrikeForm(forms.ModelForm):
    target = forms.CharField(
        label="Zielplanet", max_length=20, widget=forms.TextInput(attrs={"placeholder": "z. B. 3:42:3"})
    )

    class Meta:
        model = Strike
        fields = ["target", "window_minutes", "note", "is_drill"]
        labels = {"is_drill": "Nur eine Übung"}
        widgets = {"note": forms.TextInput(attrs={"placeholder": "z. B. Ziel des Angriffs, Treffpunkt im Chat"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["target"].initial = self.instance.coords

    def clean_target(self):
        coords = parse_coords(self.cleaned_data["target"])
        if coords is None:
            raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
        return coords

    def clean_window_minutes(self):
        minutes = self.cleaned_data["window_minutes"]
        if minutes > 24 * 60:
            raise forms.ValidationError("Höchstens 1440 Minuten (ein Tag).")
        return minutes

    def save(self, commit=True):
        self.instance.galaxy, self.instance.system, self.instance.position = self.cleaned_data["target"]
        return super().save(commit)
