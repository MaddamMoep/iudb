from django.contrib import admin

from .models import Delivery, Offer, OfferClaim, OfferLine, Order, OrderLine, ShipValue, ShipValueCost


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ["pk", "requester", "coords", "purpose", "priority", "status", "repeat_days", "created_at"]
    list_filter = ["status", "priority"]
    search_fields = ["requester__username", "purpose"]
    inlines = [OrderLineInline]


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ["line", "supplier", "quantity", "created_at"]
    search_fields = ["supplier__username"]


class OfferLineInline(admin.TabularInline):
    model = OfferLine
    extra = 0


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ["pk", "provider", "coords", "status", "created_at"]
    list_filter = ["status"]
    search_fields = ["provider__username", "note"]
    inlines = [OfferLineInline]


@admin.register(OfferClaim)
class OfferClaimAdmin(admin.ModelAdmin):
    list_display = ["line", "claimer", "coords", "quantity", "created_at", "sent_at"]
    search_fields = ["claimer__username"]


class ShipValueCostInline(admin.TabularInline):
    model = ShipValueCost
    extra = 0


@admin.register(ShipValue)
class ShipValueAdmin(admin.ModelAdmin):
    list_display = ["ship", "mode", "changed_by", "changed_at"]
    list_filter = ["mode"]
    inlines = [ShipValueCostInline]
