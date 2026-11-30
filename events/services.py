from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from accounts.models import Membership
from .access import event_memberships
from .configuration import rubric_score, validate_answers
from .models import (
    AuditEvent, Booth, Conference, Decision, Delivery, Invoice, Notification, ProgrammePublication,
    Registration, ReviewAssignment, Session, Submission, SubmissionVersion,
)


def audit(conference, actor, action, detail):
    AuditEvent.objects.create(conference=conference, actor=actor, action=action, detail=detail)


@transaction.atomic
def notify(conference, recipient, subject, body):
    notification = Notification.objects.create(conference=conference, recipient=recipient, subject=subject, body=body)
    Delivery.objects.create(
        conference=conference, notification=notification, recipient=recipient, subject=subject, body=body,
    )


@transaction.atomic
def save_submission(conference, actor, data, existing=None, finalize=False):
    if conference.status != Conference.Status.OPEN or timezone.now() > conference.submission_deadline:
        raise ValidationError("The call for submissions is closed.")
    if existing:
        submission = Submission.objects.select_for_update().get(pk=existing.pk, conference=conference, author=actor)
        if submission.status not in {Submission.Status.DRAFT, Submission.Status.REVISION, Submission.Status.SUBMITTED}:
            raise ValidationError("This submission is locked for review. Contact the conference administrator.")
        if submission.assignments.exists() and submission.status != Submission.Status.REVISION:
            raise ValidationError("Review has started; this version can no longer be edited.")
    else:
        submission = Submission(conference=conference, author=actor)
    for field in ("title", "abstract", "coauthors", "affiliation", "country", "category", "track", "keywords", "consent"):
        setattr(submission, field, data[field])
    submission.extra_answers = validate_answers(conference.custom_fields, data.get("extra_answers", {}), partial=not finalize)
    if len(submission.abstract.split()) > conference.word_limit:
        raise ValidationError(f"The abstract exceeds the {conference.word_limit}-word limit.")
    if finalize and not submission.consent:
        raise ValidationError("You must confirm consent before submitting.")
    if finalize:
        submission.status = Submission.Status.SUBMITTED
    elif submission.status == Submission.Status.SUBMITTED:
        raise ValidationError("A submitted abstract must be saved as a new submitted version.")
    submission.full_clean()
    submission.save()
    if finalize:
        number = submission.versions.count() + 1
        submission.version = number
        submission.save(update_fields=["version"])
        SubmissionVersion.objects.create(
            submission=submission, number=number,
            snapshot={field: getattr(submission, field) for field in (
                "title", "abstract", "coauthors", "affiliation", "country", "category", "track", "keywords", "extra_answers"
            )} | {"schema": conference.custom_fields},
        )
        if conference.submission_fee and not submission.invoice_id:
            from .demo_services import create_charge
            submission.invoice = create_charge(conference, actor, f"Abstract submission #{submission.pk}", conference.submission_fee)
            submission.save(update_fields=["invoice"])
        notify(conference, actor, "Abstract received", f'"{submission.title}" was received as version {number}.')
    audit(conference, actor, "abstract.submitted" if finalize else "abstract.draft", f"Submission #{submission.pk}")
    return submission


@transaction.atomic
def assign_review(conference, actor, submission, reviewer, round_number, deadline):
    submission = Submission.objects.select_for_update().get(pk=submission.pk, conference=conference)
    if submission.status not in {Submission.Status.SUBMITTED, Submission.Status.REVIEW, Submission.Status.ADDITIONAL}:
        raise ValidationError("Only submitted abstracts can be assigned.")
    if reviewer == submission.author:
        raise ValidationError("An author cannot review their own submission.")
    if not event_memberships(conference).filter(user=reviewer, role=Membership.Role.REVIEWER).exists():
        raise ValidationError("Choose an active reviewer from this organisation.")
    if deadline <= timezone.now():
        raise ValidationError("The review deadline must be in the future.")
    if not 1 <= round_number <= conference.review_rounds:
        raise ValidationError(f"Choose a review round from 1 to {conference.review_rounds}.")
    if round_number > 1:
        previous = submission.assignments.filter(round_number=round_number - 1, version=submission.version, conflict=False)
        if not previous.exists() or previous.filter(completed_at__isnull=True).exists():
            raise ValidationError(f"Complete round {round_number - 1} for the current version before assigning round {round_number}.")
    if submission.assignments.filter(reviewer=reviewer, round_number=round_number, version=submission.version).exists():
        raise ValidationError("This reviewer is already assigned to this round.")
    assignment = ReviewAssignment.objects.create(
        submission=submission, reviewer=reviewer, round_number=round_number,
        deadline=deadline, version=submission.version, rubric=conference.review_rubric,
    )
    submission.status = Submission.Status.REVIEW
    submission.save(update_fields=["status"])
    notify(conference, reviewer, "New review assignment", f"Submission #{submission.pk}, round {round_number}.")
    audit(conference, actor, "review.assigned", f"Assignment #{assignment.pk}")
    return assignment


@transaction.atomic
def complete_review(conference, actor, assignment, data, finalize):
    assignment = ReviewAssignment.objects.select_for_update().select_related("submission").get(
        pk=assignment.pk, reviewer=actor, submission__conference=conference
    )
    if assignment.completed_at or assignment.conflict:
        raise ValidationError("This review is already finalized or marked as a conflict.")
    if assignment.deadline < timezone.now():
        raise ValidationError("The review deadline has passed. Contact the committee.")
    if assignment.version != assignment.submission.version:
        raise ValidationError("This assignment refers to an older version. Contact the committee.")
    if assignment.submission.status != Submission.Status.REVIEW:
        raise ValidationError("This submission is not open for review.")
    assignment.conflict = data["conflict"]
    score = data.get("score")
    if assignment.rubric:
        assignment.criterion_scores = data.get("criterion_scores", {})
        complete = all(isinstance(assignment.criterion_scores.get(item["key"]), int) for item in assignment.rubric)
        score = rubric_score(assignment.rubric, assignment.criterion_scores) if (complete or finalize) and not assignment.conflict else None
    assignment.score = None if assignment.conflict else score
    assignment.comments = data["comments"]
    if finalize and not assignment.conflict and (not assignment.score or not assignment.comments.strip()):
        raise ValidationError("A score and comments are required to finalize a review.")
    if finalize or assignment.conflict:
        assignment.completed_at = timezone.now()
    assignment.full_clean()
    assignment.save()
    audit(conference, actor, "review.completed" if finalize else "review.saved", f"Assignment #{assignment.pk}")
    return assignment


@transaction.atomic
def record_decision(conference, actor, submission, outcome, rationale):
    submission = Submission.objects.select_for_update().get(pk=submission.pk, conference=conference)
    allowed = {
        Submission.Status.ACCEPTED, Submission.Status.REVISION,
        Submission.Status.REJECTED, Submission.Status.WAITLISTED,
        Submission.Status.DEFERRED, Submission.Status.ADDITIONAL,
    }
    if outcome not in allowed or not rationale.strip():
        raise ValidationError("Choose a supported decision and provide a rationale.")
    if submission.status not in {Submission.Status.REVIEW, Submission.Status.SUBMITTED}:
        raise ValidationError("This submission is not awaiting a committee decision.")
    for number in range(1, conference.review_rounds + 1):
        assignments = submission.assignments.filter(round_number=number, version=submission.version, conflict=False)
        if not assignments.exists() or assignments.filter(completed_at__isnull=True).exists():
            raise ValidationError("Complete all non-conflicted reviews in both rounds (or every configured round) before deciding.")
    if submission.author_id == actor.pk:
        raise ValidationError("You cannot decide on your own submission.")
    Decision.objects.create(submission=submission, actor=actor, outcome=outcome, rationale=rationale)
    submission.status = outcome
    submission.save(update_fields=["status"])
    notify(conference, submission.author, f"Decision: {submission.get_status_display()}", rationale)
    audit(conference, actor, "committee.decision", f"Submission #{submission.pk}: {outcome}")


@transaction.atomic
def convert_to_session(conference, actor, submission):
    submission = Submission.objects.select_for_update().select_related("author").get(pk=submission.pk, conference=conference)
    if submission.status != Submission.Status.ACCEPTED:
        raise ValidationError("Only accepted submissions can become sessions.")
    session, created = Session.objects.get_or_create(
        submission=submission,
        defaults={
            "conference": conference, "title": submission.title, "description": submission.abstract,
            "track": submission.track, "speaker": submission.author,
            "speaker_names": "\n".join(filter(None, [
                submission.author.get_full_name() or submission.author.username, submission.coauthors,
            ])),
        },
    )
    if created:
        audit(conference, actor, "programme.converted", f"Submission #{submission.pk} -> session #{session.pk}")
        notify(conference, submission.author, "Your presentation is ready for scheduling", session.title)
    return session


def register_attendee(conference, actor, data):
    data = data.copy()
    promo_code = data.pop("promo_code", "")
    try:
        with transaction.atomic():
            if conference.status != Conference.Status.OPEN:
                raise ValidationError("Registration is not open.")
            if not data["consent"]:
                raise ValidationError("Privacy consent is required.")
            if Registration.objects.filter(conference=conference, attendee=actor).exists():
                raise ValidationError("You are already registered for this conference.")
            changed = Conference.objects.filter(
                pk=conference.pk, status=Conference.Status.OPEN, registration_count__lt=F("capacity")
            ).update(registration_count=F("registration_count") + 1)
            if not changed:
                raise ValidationError("This conference has reached capacity or registration has closed.")
            from .demo_services import create_charge
            invoice = create_charge(conference, actor, "Conference registration", conference.registration_fee, promo_code)
            registration = Registration.objects.create(
                conference=conference, attendee=actor, invoice=invoice, **data
            )
            notify(conference, actor, "Registration confirmed", f"Welcome to {conference.name}. Your invoice is {invoice.number}.")
            audit(conference, actor, "registration.created", f"Registration #{registration.pk}")
            return registration
    except IntegrityError as exc:
        raise ValidationError("Registration could not be completed; check whether you are already registered.") from exc


@transaction.atomic
def check_in(conference, actor, registration):
    registration = Registration.objects.select_for_update().select_related("invoice").get(
        pk=registration.pk, conference=conference
    )
    if registration.invoice.status != Invoice.Status.PAID:
        raise ValidationError("The registration invoice must be paid before check-in.")
    if registration.checked_in_at:
        raise ValidationError("This attendee is already checked in.")
    registration.checked_in_at = timezone.now()
    registration.save(update_fields=["checked_in_at"])
    audit(conference, actor, "attendance.check_in", f"Registration #{registration.pk}")


def badge_token(registration):
    return signing.dumps(
        {"badge": str(registration.badge_id), "conference": registration.conference_id}, salt="conference.checkin"
    )


@transaction.atomic
def reserve_booth(conference, actor, booth):
    booth = Booth.objects.select_for_update().get(pk=booth.pk, conference=conference)
    now = timezone.now()
    eligible = Booth.objects.filter(pk=booth.pk).filter(
        Q(status=Booth.Status.AVAILABLE) | Q(status=Booth.Status.RESERVED, reserved_until__lte=now)
    )
    if not eligible.update(status=Booth.Status.RESERVED, reserved_by=actor, reserved_until=now + timedelta(minutes=30)):
        raise ValidationError("This booth is not available. Please choose another space.")
    if booth.invoice_id:
        Invoice.objects.filter(pk=booth.invoice_id, status=Invoice.Status.PENDING).update(status=Invoice.Status.VOID)
    from .demo_services import create_charge
    invoice = create_charge(conference, actor, f"Exhibition booth {booth.number}", booth.price)
    invoice.payment_deadline = now + timedelta(minutes=30)
    invoice.save(update_fields=["payment_deadline"])
    Booth.objects.filter(pk=booth.pk).update(invoice=invoice)
    notify(conference, actor, "Booth reserved for 30 minutes", f"Booth {booth.number}; pay {invoice.number} before the reservation expires.")
    audit(conference, actor, "booth.reserved", f"Booth {booth.number}")
    return invoice


def pay_sandbox(conference, actor, invoice):
    from .demo_services import transact_sandbox
    invoice.refresh_from_db()
    if invoice.status == Invoice.Status.PAID and settings.SANDBOX_PAYMENTS:
        return invoice
    return transact_sandbox(conference, actor, invoice, invoice.balance)


@transaction.atomic
def schedule_session(conference, actor, session, data):
    Conference.objects.select_for_update().get(pk=conference.pk)
    session = Session.objects.get(pk=session.pk, conference=conference)
    for name in ("room", "starts_at", "ends_at"):
        setattr(session, name, data[name])
    if "capacity" in data:
        session.capacity = data["capacity"]
    if "additional_speakers" in data:
        session.additional_speakers.set(data["additional_speakers"])
    session.full_clean()
    session.save(update_fields=["room", "starts_at", "ends_at", "capacity"])
    audit(conference, actor, "programme.scheduled", f"Session #{session.pk}")


@transaction.atomic
def publish_programme(conference, actor):
    conference = Conference.objects.select_for_update().get(pk=conference.pk)
    sessions = Session.objects.filter(conference=conference)
    if not sessions.exists() or sessions.filter(
        Q(starts_at__isnull=True) | Q(ends_at__isnull=True) | Q(room="")
    ).exists():
        raise ValidationError("Schedule every session and assign rooms before publishing.")
    for session in sessions:
        session.full_clean()
    conference.programme_published = True
    conference.save(update_fields=["programme_published"])
    previous = ProgrammePublication.objects.filter(conference=conference).count()
    ProgrammePublication.objects.create(
        conference=conference, actor=actor, version=previous + 1,
        sessions=[{
            "pk": item.pk, "title": item.title, "description": item.description, "track": item.track,
            "speaker_names": item.speaker_names, "speaker_id": item.speaker_id, "room": item.room,
            "starts_at": item.starts_at.isoformat(), "ends_at": item.ends_at.isoformat(),
        } for item in sessions],
    )
    audit(conference, actor, "programme.published", "Public programme enabled")
