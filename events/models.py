import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Organisation
from .configuration import validate_rubric, validate_schema


class Conference(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        OPEN = "open", "Registration open"
        CLOSED = "closed", "Closed"
        COMPLETE = "complete", "Completed"

    organisation = models.ForeignKey(Organisation, on_delete=models.PROTECT)
    name = models.CharField(max_length=180)
    tagline = models.CharField(max_length=240)
    description = models.TextField()
    venue = models.CharField(max_length=180)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    submission_deadline = models.DateTimeField()
    capacity = models.PositiveIntegerField(default=500, validators=[MinValueValidator(1)])
    registration_count = models.PositiveIntegerField(default=0, editable=False)
    registration_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    currency = models.CharField(max_length=3, default="KES")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    word_limit = models.PositiveIntegerField(default=350, validators=[MinValueValidator(1)])
    programme_published = models.BooleanField(default=False)
    is_demo = models.BooleanField(default=False)
    accent_color = models.CharField(max_length=7, default="#6356db")
    welcome_message = models.CharField(max_length=240, blank=True)
    custom_fields = models.JSONField(default=list, blank=True, validators=[validate_schema])
    review_rubric = models.JSONField(default=list, blank=True, validators=[validate_rubric])
    review_rounds = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1), MaxValueValidator(5)])
    review_model = models.CharField(max_length=12, default="double", choices=[
        ("double", "Double-blind"), ("single", "Single-blind"), ("open", "Open review"),
    ])
    submission_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    tax_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])

    class Meta:
        ordering = ["starts_at"]
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="conference_valid_dates"),
            models.CheckConstraint(condition=Q(registration_count__lte=F("capacity")), name="conference_capacity"),
            models.CheckConstraint(condition=Q(registration_fee__gte=0), name="nonnegative_registration_fee"),
        ]

    def clean(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError("The end must be after the start.")
        if self.capacity < self.registration_count:
            raise ValidationError("Capacity cannot be below confirmed registrations.")
        if self.pk and ReviewAssignment.objects.filter(submission__conference=self).exists():
            original = Conference.objects.get(pk=self.pk)
            if any(getattr(original, key) != getattr(self, key) for key in ("review_rounds", "review_rubric", "review_model")):
                raise ValidationError("Review settings are locked after the first assignment. Clone the conference to change them.")

    def __str__(self):
        return self.name


class EventRecord(models.Model):
    conference = models.ForeignKey(Conference, on_delete=models.CASCADE)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True


class Submission(EventRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        REVIEW = "review", "In review"
        ACCEPTED = "accepted", "Accepted"
        REVISION = "revision", "Revisions required"
        REJECTED = "rejected", "Rejected"
        WAITLISTED = "waitlisted", "Waitlisted"
        WITHDRAWN = "withdrawn", "Withdrawn"
        DEFERRED = "deferred", "Deferred"
        ADDITIONAL = "additional", "Additional review"

    class Category(models.TextChoices):
        PAPER = "paper", "Research paper"
        POSTER = "poster", "Poster"
        PANEL = "panel", "Panel proposal"

    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    title = models.CharField(max_length=220)
    abstract = models.TextField()
    coauthors = models.TextField(blank=True, help_text="Names and affiliations; one author per line.")
    affiliation = models.CharField(max_length=180)
    country = models.CharField(max_length=80)
    category = models.CharField(max_length=12, choices=Category.choices)
    track = models.CharField(max_length=100)
    keywords = models.CharField(max_length=240)
    consent = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)
    extra_answers = models.JSONField(default=dict, blank=True)
    invoice = models.OneToOneField("Invoice", on_delete=models.PROTECT, null=True, blank=True, related_name="submission")

    class Meta:
        ordering = ["-updated_at"]


class SubmissionVersion(models.Model):
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    snapshot = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["submission", "number"], name="unique_submission_version")]


class ReviewAssignment(models.Model):
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="assignments")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    round_number = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    version = models.PositiveIntegerField()
    deadline = models.DateTimeField()
    score = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])
    comments = models.TextField(blank=True)
    conflict = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    rubric = models.JSONField(default=list, blank=True)
    criterion_scores = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["round_number", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["submission", "reviewer", "round_number", "version"], name="unique_review_assignment"),
            models.CheckConstraint(condition=Q(round_number__range=(1, 5)), name="valid_review_round"),
            models.CheckConstraint(condition=Q(score__isnull=True) | Q(score__range=(1, 5)), name="valid_review_score"),
        ]


class Decision(models.Model):
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="decisions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    outcome = models.CharField(max_length=16, choices=Submission.Status.choices)
    rationale = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class Session(EventRecord):
    submission = models.OneToOneField(Submission, on_delete=models.PROTECT, null=True, blank=True, related_name="session")
    title = models.CharField(max_length=220)
    description = models.TextField()
    track = models.CharField(max_length=100)
    speaker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    speaker_names = models.TextField(blank=True)
    room = models.CharField(max_length=100, blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    capacity = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)])
    additional_speakers = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="additional_sessions")

    class Meta:
        ordering = ["starts_at", "pk"]

    def clean(self):
        if bool(self.starts_at) != bool(self.ends_at):
            raise ValidationError("Set both the session start and end.")
        if self.starts_at and self.ends_at:
            if self.ends_at <= self.starts_at:
                raise ValidationError("The session end must be after its start.")
            if self.starts_at < self.conference.starts_at or self.ends_at > self.conference.ends_at:
                raise ValidationError("Sessions must fall within conference dates.")
            overlaps = Session.objects.filter(
                conference=self.conference, starts_at__lt=self.ends_at, ends_at__gt=self.starts_at
            ).exclude(pk=self.pk)
            if self.room and overlaps.filter(room__iexact=self.room).exists():
                raise ValidationError("This room already has an overlapping session.")
            speaker_ids = set(self.additional_speakers.values_list("pk", flat=True)) if self.pk else set()
            if self.speaker_id:
                speaker_ids.add(self.speaker_id)
            if speaker_ids and overlaps.filter(Q(speaker_id__in=speaker_ids) | Q(additional_speakers__in=speaker_ids)).exists():
                raise ValidationError("This speaker already has an overlapping session.")


class Invoice(EventRecord):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        VOID = "void", "Void"
        PARTIAL = "partial", "Partially paid"
        REFUNDED = "refunded", "Refunded"

    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    description = models.CharField(max_length=220)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    paid_at = models.DateTimeField(null=True, blank=True)
    transaction_reference = models.CharField(max_length=100, blank=True)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    paid_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    refunded_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    payment_deadline = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="nonnegative_invoice"),
            models.CheckConstraint(condition=Q(paid_amount__gte=0, refunded_amount__gte=0), name="nonnegative_invoice_balances"),
            models.CheckConstraint(condition=Q(refunded_amount__lte=F("paid_amount")), name="refund_not_above_payments"),
        ]

    @property
    def number(self):
        return f"INV-{self.pk:05d}"

    @property
    def net_paid(self):
        return self.paid_amount - self.refunded_amount

    @property
    def balance(self):
        return Decimal("0") if self.status in {self.Status.VOID, self.Status.REFUNDED} else self.amount - self.net_paid


class Registration(EventRecord):
    attendee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    institution = models.CharField(max_length=180)
    category = models.CharField(max_length=80, default="Delegate")
    dietary_requirements = models.CharField(max_length=200, blank=True)
    accessibility_requirements = models.CharField(max_length=200, blank=True)
    consent = models.BooleanField(default=False)
    share_with_exhibitors = models.BooleanField(default=False)
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    badge_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["conference", "attendee"], name="unique_event_registration")]


class Booth(EventRecord):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        SOLD = "sold", "Confirmed"

    number = models.CharField(max_length=12)
    category = models.CharField(max_length=40, default="Standard")
    size = models.CharField(max_length=40, default="3m x 3m")
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE)
    reserved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    reserved_until = models.DateTimeField(null=True, blank=True)
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, null=True, blank=True)
    x = models.PositiveIntegerField(default=10, validators=[MaxValueValidator(900)])
    y = models.PositiveIntegerField(default=10, validators=[MaxValueValidator(900)])

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["conference", "number"], name="unique_booth_number"),
            models.CheckConstraint(condition=Q(price__gte=0), name="nonnegative_booth_price"),
        ]

    @property
    def available(self):
        return self.status == self.Status.AVAILABLE or (
            self.status == self.Status.RESERVED and self.reserved_until and self.reserved_until <= timezone.now()
        )


class Sponsor(EventRecord):
    name = models.CharField(max_length=160)
    package = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    contact = models.EmailField()
    deliverables = models.TextField()
    fulfilled = models.BooleanField(default=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, null=True, blank=True)
    package_definition = models.ForeignKey("SponsorshipPackage", on_delete=models.PROTECT, null=True, blank=True)
    company_profile = models.TextField(blank=True)
    approved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-amount"]


class Notification(EventRecord):
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    subject = models.CharField(max_length=220)
    body = models.TextField()
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class AuditEvent(EventRecord):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=100)
    detail = models.CharField(max_length=300)

    class Meta:
        ordering = ["-created_at"]


class ParticipantProfile(EventRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    affiliation = models.CharField(max_length=180, blank=True)
    biography = models.TextField(blank=True)
    expertise = models.CharField(max_length=500, blank=True)
    interests = models.CharField(max_length=500, blank=True)
    speaker_confirmed = models.BooleanField(default=False)
    publish_profile = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conference", "user"], name="unique_participant_profile")]


def attachment_path(instance, filename):
    from pathlib import Path
    from django.db import connection
    guest = connection.settings_dict.get("GUEST_KEY")
    prefix = f"guest-demos/{guest}/" if guest else ""
    return f"{prefix}{instance.conference_id}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}"


class Attachment(EventRecord):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, null=True, blank=True)
    purpose = models.CharField(max_length=20, choices=[
        ("supporting", "Supporting research"), ("presentation", "Presentation"),
        ("company", "Company materials"), ("contract", "Contract / deliverable"),
    ])
    title = models.CharField(max_length=180)
    file = models.FileField(upload_to=attachment_path)
    original_name = models.CharField(max_length=180)
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    scan_status = models.CharField(max_length=20, default="demo_unscanned")

    class Meta:
        ordering = ["-created_at"]


class Exhibitor(EventRecord):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    website = models.URLField(blank=True)
    contact_email = models.EmailField()
    representatives = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="represented_exhibitors")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conference", "owner"], name="unique_exhibitor_owner")]


class Lead(models.Model):
    exhibitor = models.ForeignKey(Exhibitor, on_delete=models.CASCADE)
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT)
    captured_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    notes = models.TextField(blank=True)
    follow_up = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["exhibitor", "registration"], name="unique_exhibitor_lead")]
        ordering = ["-created_at"]


class SponsorshipPackage(EventRecord):
    name = models.CharField(max_length=80)
    price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    benefits = models.TextField()
    slots = models.PositiveSmallIntegerField(default=5, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["-price"]
        constraints = [models.UniqueConstraint(fields=["conference", "name"], name="unique_sponsor_package")]

    def __str__(self):
        return self.name


class PromoCode(EventRecord):
    code = models.CharField(max_length=30)
    kind = models.CharField(max_length=10, choices=[("percent", "Percentage"), ("fixed", "Fixed amount")])
    value = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    expires_at = models.DateTimeField()
    usage_limit = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)])
    used = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["conference", "code"], name="unique_event_promo")]


class PaymentEntry(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="entries")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=[("payment", "Sandbox payment"), ("refund", "Sandbox refund")])
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    idempotency_key = models.UUIDField(unique=True, default=uuid.uuid4)
    note = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="positive_payment_entry")]


class Delivery(EventRecord):
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, null=True, blank=True)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    channel = models.CharField(max_length=8, choices=[("email", "Email"), ("sms", "SMS")], default="email")
    subject = models.CharField(max_length=220)
    body = models.TextField()
    status = models.CharField(max_length=12, default="queued", choices=[
        ("queued", "Queued"), ("simulated", "Simulated locally"), ("failed", "Failed"),
    ])
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=240, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ProgrammePublication(EventRecord):
    version = models.PositiveIntegerField()
    sessions = models.JSONField(default=list)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["conference", "version"], name="unique_programme_publication")]


class PersonalAgenda(models.Model):
    session = models.ForeignKey(Session, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "user"], name="unique_personal_agenda")]


class SessionAttendance(models.Model):
    session = models.ForeignKey(Session, on_delete=models.CASCADE)
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT)
    checked_in_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "registration"], name="unique_session_attendance")]
