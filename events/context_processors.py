from .access import conferences_for, permitted
from .models import Conference, Notification


def workspace(request):
    conference = getattr(request, "conference", None)
    membership = getattr(request, "membership", None)
    if conference is None or membership is None:
        return {}
    return {
        "conference": conference,
        "membership": membership,
        "event_choices": conferences_for(request.user).select_related("organisation").order_by("organisation__name", "starts_at"),
        "can_configure": permitted(membership.role, "configure"),
        "can_manage_submissions": permitted(membership.role, "submissions"),
        "can_decide": permitted(membership.role, "decide"),
        "can_registrations": permitted(membership.role, "registrations"),
        "can_programme": permitted(membership.role, "programme"),
        "can_finance": permitted(membership.role, "finance"),
        "can_exhibition": permitted(membership.role, "exhibition"),
        "can_reports": permitted(membership.role, "reports"),
        "can_members": membership.role == "admin" and not membership.restrict_to_events,
        "unread_count": Notification.objects.filter(
            conference=conference, recipient=request.user, read_at__isnull=True
        ).count(),
    }
