from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AuditEvent, Invite, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ["username", "role", "game_rank", "home_planet", "is_active", "last_login"]
    list_filter = ["role", "game_rank", "is_active"]
    fieldsets = [
        (None, {"fields": ["username", "password"]}),
        ("Allianz", {"fields": ["role", "game_rank", "home_planet", "notes"]}),
        ("Status", {"fields": ["is_active", "is_superuser", "last_login", "date_joined"]}),
    ]
    add_fieldsets = [(None, {"classes": ["wide"], "fields": ["username", "role", "password1", "password2"]})]


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ["note", "role", "created_by", "created_at", "expires_at", "used_by", "revoked"]
    readonly_fields = ["token_hash", "created_by", "used_by", "used_at"]


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ["created_at", "user", "acting_admin", "action", "message", "ip_address"]
    list_filter = ["action"]
    readonly_fields = [f.name for f in AuditEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
