from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Membership, Organisation, User

admin.site.register(User, UserAdmin)
admin.site.register(Membership)


@admin.register(Organisation)
class OrganisationAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "plan", "quote_email", "quote_requested_at"]
    list_filter = ["plan", ("quote_requested_at", admin.EmptyFieldListFilter)]
    readonly_fields = ["quote_email", "quote_requested_at"]
    search_fields = ["name", "slug", "quote_email"]

    def save_model(self, request, obj, form, change):
        if obj.plan == Organisation.Plan.PRO:
            obj.quote_email = ""
            obj.quote_requested_at = None
        super().save_model(request, obj, form, change)
