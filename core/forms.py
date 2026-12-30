from django import forms

from .models import SiteSettings, parse_points, parse_weights


class SiteSettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = [
            "alliance_name",
            "alliance_tag",
            "game_url",
            "rating_outstanding_points",
            "rating_very_good_points",
            "rating_medium_points",
            "rating_moon_points",
            "rating_special_points",
            "rating_genetics_points",
            "scan_fresh_days",
            "scan_old_days",
            "reservation_days",
            "scan_claim_days",
            "transfer_weights",
            "guests_see_economy",
            "allow_bookmarklet",
            "allow_userscript",
            "allow_mcp",
            "allow_mcp_write",
        ]
        widgets = {
            "rating_special_points": forms.Textarea(attrs={"rows": 4}),
            "transfer_weights": forms.Textarea(attrs={"rows": 4}),
        }

    def clean(self):
        data = super().clean()
        if data.get("rating_medium_points") is not None and data.get("rating_very_good_points") is not None:
            if data["rating_medium_points"] >= data["rating_very_good_points"]:
                self.add_error("rating_medium_points", "Muss kleiner als die Schwelle für „sehr gut“ sein.")
        if data.get("rating_very_good_points") is not None and data.get("rating_outstanding_points") is not None:
            if data["rating_very_good_points"] >= data["rating_outstanding_points"]:
                self.add_error("rating_very_good_points", "Muss kleiner als die Schwelle für „herausragend“ sein.")
        if data.get("scan_fresh_days") and data.get("scan_old_days"):
            if data["scan_fresh_days"] >= data["scan_old_days"]:
                self.add_error("scan_fresh_days", "Muss kleiner als „veraltet ab“ sein.")
        return data

    def clean_transfer_weights(self):
        text = self.cleaned_data["transfer_weights"]
        try:
            parse_weights(text)
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error
        return text

    def clean_rating_special_points(self):
        text = self.cleaned_data["rating_special_points"]
        try:
            parse_points(text)
        except ValueError as error:
            raise forms.ValidationError(str(error)) from error
        return text
