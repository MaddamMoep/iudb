from django import forms

from ingest.parsers.util import parse_coords
from techtree.models import Resource, TechItem

from .models import NOT_TRANSPORTABLE, Offer, Order


def orderable_resources():
    return Resource.objects.exclude(key__in=NOT_TRANSPORTABLE)


def orderable_ships():
    return TechItem.objects.filter(kind=TechItem.Kind.SHIP).order_by("name")


def clean_coords(value):
    coords = parse_coords(value)
    if coords is None:
        raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
    return coords


class ItemQuantitiesForm(forms.Form):
    """Base form with one quantity field per transportable resource and per known ship.

    Pass ``lines`` to edit existing lines: a quantity cannot drop below what is already done
    (``done_attr`` of the line, e.g. delivered), so a line with progress cannot be removed.
    """

    done_attr = "delivered"
    done_label = "geliefert"

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.resource_fields = []
        self.ship_fields = []
        existing = {(line.resource_id, line.ship_id): line for line in lines}
        for resource in orderable_resources():
            name = f"res_{resource.pk}"
            self.fields[name] = self._quantity_field(resource.name, existing.get((resource.pk, None)))
            self.resource_fields.append((name, resource))
        for ship in orderable_ships():
            name = f"ship_{ship.pk}"
            self.fields[name] = self._quantity_field(ship.name, existing.get((None, ship.pk)))
            self.ship_fields.append((name, ship))

    def _quantity_field(self, label, line):
        if line is None:
            return forms.IntegerField(label=label, min_value=0, required=False)
        done = getattr(line, self.done_attr)
        field = forms.IntegerField(label=label, min_value=done or 0, required=bool(done), initial=line.quantity)
        if done:
            field.help_text = f"{self.done_label}: {done:,}".replace(",", ".")
            field.error_messages["required"] = f"Schon teilweise {self.done_label}, kann nicht entfernt werden."
            field.error_messages["min_value"] = f"Nicht weniger als schon {self.done_label} (%(limit_value)s)."
        return field

    def clean(self):
        cleaned = super().clean()
        if not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        return cleaned

    def items(self):
        """(resource, ship, quantity) for every field with a quantity above zero."""
        result = []
        for name, resource in self.resource_fields:
            if self.cleaned_data.get(name):
                result.append((resource, None, self.cleaned_data[name]))
        for name, ship in self.ship_fields:
            if self.cleaned_data.get(name):
                result.append((None, ship, self.cleaned_data[name]))
        return result

    def bound_resource_fields(self):
        return [self[name] for name, _ in self.resource_fields]

    def bound_ship_fields(self):
        return [self[name] for name, _ in self.ship_fields]


class OrderForm(ItemQuantitiesForm):
    """Order header plus the quantities; lines carry delivered quantities when editing."""

    target = forms.CharField(label="Zielplanet", max_length=20, help_text="Koordinaten, z. B. 3:42:3")
    priority = forms.TypedChoiceField(
        label="Priorität", choices=Order.Priority.choices, coerce=int, initial=Order.Priority.NORMAL
    )
    purpose = forms.CharField(label="Zweck", max_length=100, required=False, help_text="z. B. Ausbau Werft")
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    repeat_days = forms.IntegerField(
        label=Order._meta.get_field("repeat_days").verbose_name,
        help_text=Order._meta.get_field("repeat_days").help_text,
        min_value=1,
        max_value=365,
        required=False,
    )

    def clean_target(self):
        return clean_coords(self.cleaned_data["target"])


class OfferForm(ItemQuantitiesForm):
    """Offer header plus the quantities; lines carry claimed quantities when editing."""

    done_attr = "claimed"
    done_label = "vergeben"

    origin = forms.CharField(label="Startplanet", max_length=20, help_text="Von wo du verschickst, z. B. 3:42:3")
    note = forms.CharField(
        label="Notiz",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="z. B. bis wann das Angebot gilt oder für wen es gedacht ist",
    )

    def clean_origin(self):
        return clean_coords(self.cleaned_data["origin"])


class LineQuantitiesForm(forms.Form):
    """One quantity field per line that still has something open (``remaining``)."""

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.lines = [line for line in lines if line.remaining > 0]
        for line in self.lines:
            self.fields[f"line_{line.pk}"] = forms.IntegerField(
                label=str(line.item), min_value=0, max_value=line.remaining, required=False
            )

    def clean(self):
        cleaned = super().clean()
        if not self.errors and not self.items():
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        return cleaned

    def items(self):
        return [
            (line, self.cleaned_data[f"line_{line.pk}"])
            for line in self.lines
            if self.cleaned_data.get(f"line_{line.pk}")
        ]

    def rows(self):
        return [(line, self[f"line_{line.pk}"]) for line in self.lines]


class DeliveryForm(LineQuantitiesForm):
    """What a member sent for an order."""


class ClaimForm(LineQuantitiesForm):
    """What a member claims from an offer, and for which of their planets."""

    target = forms.CharField(label="Zielplanet", max_length=20, help_text="Koordinaten, z. B. 3:42:3")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.order_fields(["target"])  # the planet first, then the quantities

    def clean_target(self):
        return clean_coords(self.cleaned_data["target"])


STATUS_FILTER = [("open", "offen"), ("done", "erledigt"), ("cancelled", "storniert"), ("all", "alle")]


class OrderFilterForm(forms.Form):
    status = forms.ChoiceField(label="Status", choices=STATUS_FILTER, required=False)
    mine = forms.BooleanField(label="nur meine", required=False)


OFFER_STATUS_FILTER = [(value, label) for value, label in Offer.Status.choices] + [("all", "alle")]


class OfferFilterForm(OrderFilterForm):
    status = forms.ChoiceField(label="Status", choices=OFFER_STATUS_FILTER, required=False)
