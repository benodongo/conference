from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from accounts.models import Membership
from .models import Conference

CAPABILITIES = {
    "configure": {"admin", "manager"},
    "submissions": {"admin", "manager", "chair"},
    "decide": {"admin", "chair"},
    "registrations": {"admin", "manager", "staff"},
    "programme": {"admin", "manager", "programme"},
    "finance": {"admin", "finance"},
    "exhibition": {"admin", "manager"},
    "reports": {"admin", "manager", "chair", "finance"},
    "audit": {"admin"},
}


def memberships(user):
    return Membership.objects.filter(user=user).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    )


def permitted(role, capability):
    return role in CAPABILITIES.get(capability, set())


def conferences_for(user):
    active = memberships(user)
    return Conference.objects.filter(
        Q(organisation_id__in=active.filter(restrict_to_events=False).values("organisation_id"))
        | Q(allowed_memberships__in=active.filter(restrict_to_events=True), allowed_memberships__organisation_id=F("organisation_id"))
    ).distinct()


def event_memberships(conference):
    return Membership.objects.filter(organisation=conference.organisation).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())
    ).filter(Q(restrict_to_events=False) | Q(conferences=conference)).distinct()


def conference_view(capability=None):
    def decorate(view):
        @login_required
        @wraps(view)
        def wrapped(request, conference_id, *args, **kwargs):
            request.conference = get_object_or_404(
                conferences_for(request.user).select_related("organisation"),
                pk=conference_id,
            )
            request.membership = memberships(request.user).get(organisation_id=request.conference.organisation_id)
            if capability and not permitted(request.membership.role, capability):
                raise PermissionDenied("Your role does not permit this operation.")
            return view(request, conference_id, *args, **kwargs)
        return wrapped
    return decorate
