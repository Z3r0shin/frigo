from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

from .models import BoardSettings, Category, Member

User = get_user_model()

admin.site.site_header = "Babillard familial — administration"
admin.site.site_title = "Administration du babillard"
admin.site.index_title = "Comptes, membres et catégories"
admin.site.site_url = "/"


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "account")
    list_filter = ("role",)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "active")
    list_editable = ("order", "active")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BoardSettings)
class BoardSettingsAdmin(admin.ModelAdmin):
    list_display = ("recent_days", "warning_hour")

    def has_add_permission(self, request):
        return not BoardSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


class NoDeleteUserAdmin(UserAdmin):
    """Accounts are never deleted; an account is switched off instead."""

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.unregister(User)
admin.site.register(User, NoDeleteUserAdmin)
