from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    pass


class Organisation(models.Model):
    class Plan(models.TextChoices):
        FREE = "free", "Free"
        PRO = "pro", "Pro"

    LIMITS = {Plan.FREE: 2, Plan.PRO: 20}
    name = models.CharField(max_length=180)
    slug = models.SlugField(unique=True)
    plan = models.CharField(max_length=8, choices=Plan.choices, default=Plan.FREE)
    quote_email = models.EmailField(blank=True)
    quote_requested_at = models.DateTimeField(null=True, blank=True)

    @property
    def conference_limit(self):
        return self.LIMITS[self.plan]

    def has_conference_slot(self):
        # Serialize creation and cloning on the same organisation until commit.
        locked = Organisation.objects.select_for_update().get(pk=self.pk)
        return locked.conference_set.count() < locked.conference_limit

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "Organisation administrator"
        MANAGER = "manager", "Conference manager"
        CHAIR = "chair", "Committee chair"
        REVIEWER = "reviewer", "Reviewer"
        AUTHOR = "author", "Author"
        ATTENDEE = "attendee", "Attendee"
        EXHIBITOR = "exhibitor", "Exhibitor / sponsor"
        FINANCE = "finance", "Finance officer"
        PROGRAMME = "programme", "Programme coordinator"
        STAFF = "staff", "Event staff"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="memberships")
    organisation = models.ForeignKey(Organisation, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices)
    expires_at = models.DateTimeField(null=True, blank=True)
    restrict_to_events = models.BooleanField(default=False)
    conferences = models.ManyToManyField("events.Conference", blank=True, related_name="allowed_memberships")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "organisation"], name="unique_org_membership"),
        ]

    @property
    def active(self):
        return self.expires_at is None or self.expires_at > timezone.now()
