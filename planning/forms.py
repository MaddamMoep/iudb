from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import TechItem

from .evaluate import has_levels
from .models import BuildPlan, PlanGoal

MAX_AMOUNT = 100_000


class PlanForm(forms.ModelForm):
    class Meta:
        model = BuildPlan
        fields = ["name", "from_scratch"]
        labels = {"from_scratch": "Neustart: ab null planen, ohne meine vorhandenen Gebäude, Forschungen und Vorräte"}
        help_texts = {"from_scratch": ""}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "z. B. Weg zur großen Werft"})}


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
        item, amount = self.target_item(), data.get("amount")
        if item is None or amount is None:
            return data
        if item.kind == TechItem.Kind.RESEARCH:
            data["amount"], data["planet"] = 1, ""  # researched once, for all planets
            return data
        if amount < 1 or amount > MAX_AMOUNT:
            self.add_error("amount", f"Bitte eine Zahl von 1 bis {MAX_AMOUNT} angeben.")
        highest = (item.attributes or {}).get("max_level")
        if has_levels(item) and highest and amount > highest:
            self.add_error("amount", f"{item.name} hat höchstens Stufe {highest}.")
        return data


class NewGoalForm(GoalForm):
    item = forms.ModelChoiceField(
        TechItem.objects.filter(is_placeholder=False),
        to_field_name="slug",
        label="Ziel",
        error_messages={"required": "Bitte ein Ziel wählen.", "invalid_choice": "Dieses Ziel gibt es nicht."},
    )

    class Meta(GoalForm.Meta):
        fields = ["item", "amount", "planet"]

    def target_item(self):
        return self.cleaned_data.get("item")
