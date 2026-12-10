from django.contrib import admin

from .models import Journal, Reglages


@admin.register(Reglages)
class ReglagesAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not Reglages.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Journal)
class JournalAdmin(admin.ModelAdmin):
    list_display = ("quand", "qui", "action", "detail")
    list_filter = ("action",)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False
