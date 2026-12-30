from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import TechItem

from .evaluate import has_levels
from .models import BuildPlan, PlanGoal, TeamGoal

MAX_AMOUNT = 100_000


class PlanForm(forms.ModelForm):
    class Meta:
        model = BuildPlan
        fields = ["name", "from_scratch"]
        labels = {"from_scratch": "Neustart: ab null planen, ohne meine vorhandenen Gebäude, Forschungen und Vorräte"}
        help_texts = {"from_scratch": ""}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "z. B. Weg zur großen Werft"})}


def check_amount(form: forms.Form, item: TechItem | None, data: dict) -> None:
    """Research is done once; otherwise the amount has to be possible."""
    amount = data.get("amount")
    if item is None or amount is None:
        return
    if item.kind == TechItem.Kind.RESEARCH:
        data["amount"] = 1
        return
    if amount < 1 or amount > MAX_AMOUNT:
        form.add_error("amount", f"Bitte eine Zahl von 1 bis {MAX_AMOUNT} angeben.")
    highest = (item.attributes or {}).get("max_level")
    if has_levels(item) and highest and amount > highest:
        form.add_error("amount", f"{item.name} hat höchstens Stufe {highest}.")


def item_field() -> forms.ModelChoiceField:
    return forms.ModelChoiceField(
        TechItem.objects.filter(is_placeholder=False),
        to_field_name="slug",
        label="Ziel",
        error_messages={"required": "Bitte ein Ziel wählen.", "invalid_choice": "Dieses Ziel gibt es nicht."},
    )


class GoalForm(forms.ModelForm):
    """Amount and planet of a goal; the item of an existing goal stays."""

    class Meta:
        model = PlanGoal
        fields = ["amount", "planet"]
        widgets = {
            "amount": forms.NumberInput(attrs={"min": 1, "max": MAX_AMOUNT}),
            "planet": forms.TextInput(attrs={"placeholder": "egal, oder z. B. 3:42:3", "list": "eigene-planeten"}),
        }

    def target_item(self) -> TechItem | None:
        return self.instance.item

    def clean_planet(self):
        planet = self.cleaned_data["planet"].strip()
        coords = parse_coords(planet) if planet else None
        return ":".join(map(str, coords)) if coords else planet

    def clean(self):
        data = super().clean()
        item = self.target_item()
        check_amount(self, item, data)
        if item is not None and item.kind == TechItem.Kind.RESEARCH:
            data["planet"] = ""  # counts for all planets
        return data


class NewGoalForm(GoalForm):
    item = item_field()

    class Meta(GoalForm.Meta):
        fields = ["item", "amount", "planet"]

    def target_item(self):
        return self.cleaned_data.get("item")


class TeamGoalForm(forms.ModelForm):
    """A team goal without its item, which stays once the goal exists."""

    class Meta:
        model = TeamGoal
        fields = ["amount", "wanted", "due", "note"]
        widgets = {
            "amount": forms.NumberInput(attrs={"min": 1, "max": MAX_AMOUNT}),
            "wanted": forms.NumberInput(attrs={"min": 1, "max": 1000, "placeholder": "alle"}),
            "due": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "note": forms.TextInput(attrs={"placeholder": "z. B. wofür"}),
        }

    def target_item(self) -> TechItem | None:
        return self.instance.item

    def clean_wanted(self):
        wanted = self.cleaned_data["wanted"]
        if wanted is not None and not 1 <= wanted <= 1000:
            raise forms.ValidationError("Bitte mindestens 1 Mitglied angeben, oder leer lassen für alle.")
        return wanted

    def clean(self):
        data = super().clean()
        check_amount(self, self.target_item(), data)
        return data


class NewTeamGoalForm(TeamGoalForm):
    item = item_field()

    class Meta(TeamGoalForm.Meta):
        fields = ["item", "amount", "wanted", "due", "note"]

    def target_item(self):
        return self.cleaned_data.get("item")
