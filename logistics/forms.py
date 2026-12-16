import re

from django import forms
from django.db.models import Q
from django.utils.html import format_html

from ingest.parsers.util import parse_coords
from techtree.models import Cost, Resource, TechItem

from .models import NOT_TRANSPORTABLE, Offer, Order

EMPTY_SHIP_ROWS = 3  # blank ship rows on a new form; JavaScript adds more on demand
MAX_SHIP_ROWS = 100
SHIP_ROW_RE = re.compile(r"^ship_(?:row|qty)_(\d+)$")


def orderable_resources():
    """Transportable resources the game knows: canonical ones and those that appear in costs.

    Leftovers of old parser versions (a resource nothing refers to) do not show up."""
    canonical = {key for key, _, _ in Resource.ALIASES.values()}
    known = Q(key__in=canonical) | Q(pk__in=Cost.objects.values("resource"))
    return Resource.objects.filter(known).exclude(key__in=NOT_TRANSPORTABLE)


def orderable_ships():
    return TechItem.objects.filter(kind=TechItem.Kind.SHIP).order_by("name")


def ship_label(ship) -> str:
    """Ships only known from requirements carry the lower-case game id as name: "atombomber"."""
    return ship.name[:1].upper() + ship.name[1:]


def clean_coords(value):
    coords = parse_coords(value)
    if coords is None:
        raise forms.ValidationError("Bitte Koordinaten wie 3:42:3 angeben.")
    return coords


class ItemQuantitiesForm(forms.Form):
    """Base form for the items of an order or offer.

    Resources get one quantity field each (there are few). Ships are many, so they come as rows
    of "ship + quantity" (``ship_row_N`` / ``ship_qty_N``); a page script adds rows. Pass
    ``lines`` to edit existing lines: a line with progress (``done_attr``, e.g. delivered) keeps
    a fixed field and cannot drop below what is done, so it cannot be removed.
    """

    done_attr = "delivered"
    done_label = "geliefert"

    def __init__(self, *args, lines=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.resource_fields = []
        self.ship_fields = []  # ships with progress: fixed fields
        existing = {(line.resource_id, line.ship_id): line for line in lines}
        for resource in orderable_resources():
            name = f"res_{resource.pk}"
            self.fields[name] = self._quantity_field(resource.name, existing.get((resource.pk, None)))
            self.resource_fields.append((name, resource))

        ships = list(orderable_ships())
        self.ships = {ship.pk: ship for ship in ships}
        open_lines = []
        for line in lines:
            if line.ship_id is None or line.ship_id not in self.ships:
                continue
            if getattr(line, self.done_attr):
                name = f"ship_{line.ship_id}"
                self.fields[name] = self._quantity_field(ship_label(self.ships[line.ship_id]), line)
                self.ship_fields.append((name, self.ships[line.ship_id]))
            else:
                open_lines.append(line)
        fixed = {ship.pk for _, ship in self.ship_fields}
        self.ship_choices = [("", "Schiff wählen …")] + [
            (str(ship.pk), ship_label(ship)) for ship in ships if ship.pk not in fixed
        ]
        if self.is_bound:
            used = [int(m.group(1)) for key in self.data if (m := SHIP_ROW_RE.match(key))]
            count = min(max(used, default=-1) + 2, MAX_SHIP_ROWS)  # one blank row to spare
        else:
            count = len(open_lines) + EMPTY_SHIP_ROWS
        self.ship_row_count = count
        for index in range(count):
            line = open_lines[index] if index < len(open_lines) else None
            self.fields[f"ship_row_{index}"] = forms.ChoiceField(
                label="Schiff",
                choices=self.ship_choices,
                required=False,
                initial=str(line.ship_id) if line else "",
            )
            self.fields[f"ship_qty_{index}"] = forms.IntegerField(
                label="Menge", min_value=0, required=False, initial=line.quantity if line else None
            )
        for name, field in self.fields.items():
            if name.startswith(("res_", "ship_")) and isinstance(field, forms.IntegerField):
                field.widget.attrs.update(inputmode="numeric", placeholder="0")
            if name.startswith("ship_row_") or name.startswith("ship_qty_"):
                field.widget.attrs["aria-label"] = field.label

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
        self._ship_rows = {}
        for index in range(self.ship_row_count):
            pk, quantity = cleaned.get(f"ship_row_{index}"), cleaned.get(f"ship_qty_{index}")
            if quantity and not pk:
                self.add_error(f"ship_row_{index}", "Bitte ein Schiff wählen.")
            elif pk and quantity:
                self._ship_rows[int(pk)] = self._ship_rows.get(int(pk), 0) + quantity  # same ship twice: added up
        quantity_names = [name for name in self.fields if name.startswith(("res_", "ship_"))]
        if not self.items() and not any(name in self.errors for name in quantity_names):
            raise forms.ValidationError("Bitte mindestens eine Menge angeben.")
        return cleaned

    def items(self):
        """(resource, ship, quantity) for every resource or ship with a quantity above zero."""
        result = []
        for name, resource in self.resource_fields:
            if self.cleaned_data.get(name):
                result.append((resource, None, self.cleaned_data[name]))
        for name, ship in self.ship_fields:
            if self.cleaned_data.get(name):
                result.append((None, ship, self.cleaned_data[name]))
        for pk, quantity in getattr(self, "_ship_rows", {}).items():
            result.append((None, self.ships[pk], quantity))
        return result

    def bound_resource_fields(self):
        return [self[name] for name, _ in self.resource_fields]

    def bound_ship_fields(self):
        return [self[name] for name, _ in self.ship_fields]

    def ship_rows(self):
        return [(self[f"ship_row_{i}"], self[f"ship_qty_{i}"]) for i in range(self.ship_row_count)]

    def empty_ship_row(self):
        """One blank row with the index placeholder ``__N__``, for the page script to copy."""
        select = forms.Select(choices=self.ship_choices).render(
            "ship_row___N__", "", attrs={"id": "id_ship_row___N__", "aria-label": "Schiff"}
        )
        quantity = forms.NumberInput().render(
            "ship_qty___N__",
            None,
            attrs={
                "id": "id_ship_qty___N__",
                "min": "0",
                "inputmode": "numeric",
                "placeholder": "0",
                "aria-label": "Menge",
            },
        )
        return format_html("{}{}", select, quantity)


class OrderForm(ItemQuantitiesForm):
    """Order header plus the quantities; lines carry delivered quantities when editing."""

    target = forms.CharField(label="Zielplanet", max_length=20, help_text="Koordinaten, z. B. 3:42:3")
    priority = forms.TypedChoiceField(
        label="Priorität", choices=Order.Priority.choices, coerce=int, initial=Order.Priority.NORMAL
    )
    purpose = forms.CharField(label="Zweck", max_length=100, required=False, help_text="z. B. Ausbau Werft")
    note = forms.CharField(label="Notiz", required=False, widget=forms.Textarea(attrs={"rows": 2}))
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
        widget=forms.Textarea(attrs={"rows": 2}),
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
