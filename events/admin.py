from django.contrib import admin
from .models import Conference

admin.site.site_header = "DSA Platform Administration"
admin.site.site_title = "DSA Platform"


@admin.register(Conference)
class ConferenceAdmin(admin.ModelAdmin):
    list_display = ["name", "organisation", "status", "starts_at", "is_demo"]
    list_filter = ["status", "organisation"]

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
