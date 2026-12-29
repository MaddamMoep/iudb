from django import forms

from ingest.parsers.util import parse_coords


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
