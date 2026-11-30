import hashlib
import re
import uuid
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from accounts.models import Membership
from .access import event_memberships
from .models import (
    Attachment, Booth, Conference, Delivery, Exhibitor, Invoice, Lead, ParticipantProfile,
    PaymentEntry, PersonalAgenda, PromoCode, ProgrammePublication, Registration,
    ReviewAssignment, Session, SessionAttendance, Sponsor, SponsorshipPackage, Submission,
)
from .services import audit, notify


def money(value):
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError("Enter a valid monetary amount.") from exc
    if not amount.is_finite() or not 0 <= amount <= Decimal("99999999.99") or amount != amount.quantize(Decimal("0.01")):
        raise ValidationError("Amounts must be nonnegative and have at most two decimal places.")
    return amount


@transaction.atomic
def create_charge(conference, owner, description, subtotal, promo_code=""):
    subtotal = money(subtotal)
    discount = Decimal("0")
    if promo_code:
        promo = PromoCode.objects.select_for_update().filter(conference=conference, code=promo_code.upper().strip()).first()
        if not promo or promo.expires_at <= timezone.now() or promo.used >= promo.usage_limit:
            raise ValidationError("This promotional code is invalid, expired or fully used.")
        if promo.kind == "percent" and not 0 < promo.value <= 100:
            raise ValidationError("The promotional code is incorrectly configured.")
        discount = subtotal * promo.value / 100 if promo.kind == "percent" else min(subtotal, promo.value)
        if not PromoCode.objects.filter(pk=promo.pk, used__lt=F("usage_limit")).update(used=F("used") + 1):
            raise ValidationError("This promotional code has reached its usage limit.")
    discount = discount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax = ((subtotal - discount) * conference.tax_percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amount = money(subtotal - discount + tax)
    return Invoice.objects.create(
        conference=conference, owner=owner, description=description, subtotal=subtotal,
        discount_amount=discount, tax_amount=tax, amount=amount,
        status=Invoice.Status.PAID if amount == 0 else Invoice.Status.PENDING,
        paid_at=timezone.now() if amount == 0 else None,
    )


@transaction.atomic
def transact_sandbox(conference, actor, invoice, amount, idempotency_key=None, note="", kind="payment"):
    if not settings.SANDBOX_PAYMENTS:
        raise ValidationError("Sandbox payments are disabled. No live payment provider is configured.")
    amount = money(amount)
    if amount <= 0 or kind not in {"payment", "refund"}:
        raise ValidationError("Enter a positive amount and supported transaction type.")
    key = idempotency_key or uuid.uuid4()
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, conference=conference)
    previous = PaymentEntry.objects.filter(idempotency_key=key).first()
    if previous:
        if previous.invoice_id != invoice.pk or previous.amount != amount or previous.kind != kind:
            raise ValidationError("This transaction key was already used for a different request.")
        return invoice
    if invoice.status == Invoice.Status.VOID:
        raise ValidationError("This invoice is no longer payable.")
    booth = Booth.objects.select_for_update().filter(invoice=invoice).first()
    if kind == "payment":
        if invoice.status == Invoice.Status.REFUNDED:
            raise ValidationError("This invoice was fully refunded and is closed.")
        if invoice.payment_deadline and invoice.payment_deadline <= timezone.now():
            raise ValidationError("This reservation has expired. Contact finance about any partial payment.")
        if amount > invoice.balance:
            raise ValidationError("The payment exceeds the outstanding balance.")
        if booth and booth.status != Booth.Status.SOLD and (
            booth.status != Booth.Status.RESERVED or booth.reserved_until <= timezone.now()
        ):
            raise ValidationError("This booth reservation has expired. Reserve an available booth again.")
        invoice.paid_amount += amount
        if invoice.balance == 0:
            invoice.status = Invoice.Status.PAID
            invoice.paid_at = timezone.now()
            if booth:
                booth.status = Booth.Status.SOLD
                booth.save(update_fields=["status"])
        else:
            invoice.status = Invoice.Status.PARTIAL
    else:
        if not note.strip():
            raise ValidationError("A refund rationale is required.")
        if amount > invoice.net_paid:
            raise ValidationError("The refund exceeds the net amount paid.")
        if Registration.objects.filter(invoice=invoice, checked_in_at__isnull=False).exists():
            raise ValidationError("A checked-in registration cannot be refunded in this demo.")
        invoice.refunded_amount += amount
        invoice.status = Invoice.Status.REFUNDED if invoice.net_paid == 0 else Invoice.Status.PARTIAL
        if booth and invoice.net_paid == 0:
            booth.status = Booth.Status.AVAILABLE
            booth.reserved_by = None
            booth.reserved_until = None
            booth.invoice = None
            booth.save(update_fields=["status", "reserved_by", "reserved_until", "invoice"])
    PaymentEntry.objects.create(
        invoice=invoice, actor=actor, kind=kind, amount=amount, idempotency_key=key, note=note,
    )
    invoice.transaction_reference = f"SANDBOX-{key}"
    invoice.save(update_fields=["paid_amount", "refunded_amount", "status", "paid_at", "transaction_reference"])
    notify(conference, invoice.owner, f"Sandbox {kind} recorded", f"{invoice.number}: {conference.currency} {amount:.2f}. No real money moved.")
    audit(conference, actor, "payment.sandbox" if kind == "payment" else "payment.refund", f"{invoice.number}: {amount:.2f}")
    return invoice


def inspect_upload(upload):
    if upload.size > 10 * 1024 * 1024:
        raise ValidationError("The file exceeds the 10 MB limit.")
    extension = Path(upload.name).suffix.lower()
    content = upload.read()
    upload.seek(0)
    if not content:
        raise ValidationError("Empty files are not allowed.")
    if extension == ".pdf" and content.startswith(b"%PDF-"):
        return content
    if extension == ".png" and content.startswith(b"\x89PNG\r\n\x1a\n") and len(content) >= 24:
        return content
    if extension == ".txt":
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationError("Text files must use UTF-8 encoding.") from exc
        if b"\x00" not in content:
            return content
    raise ValidationError("Only matching PDF, PNG or UTF-8 text files are permitted.")


def store_upload(conference, actor, data):
    submission = data.get("submission")
    if submission and (submission.conference_id != conference.pk or submission.author_id != actor.pk):
        raise ValidationError("You may attach files only to your own submissions in this conference.")
    upload = data["file"]
    content = inspect_upload(upload)
    item = Attachment(
        conference=conference, owner=actor, submission=submission, title=data["title"],
        purpose=data["purpose"], original_name=Path(upload.name).name[:180],
        sha256=hashlib.sha256(content).hexdigest(), size=len(content),
    )
    item.file.save(item.original_name, upload, save=False)
    try:
        with transaction.atomic():
            item.save()
            audit(conference, actor, "file.uploaded", f"Attachment #{item.pk}; demo unscanned")
    except DatabaseError:
        item.file.delete(save=False)
        raise
    return item


def resolve_badge(conference, token):
    value = token.strip()
    if value.startswith("DSA:"):
        try:
            badge_id = uuid.UUID(value[4:])
        except ValueError as exc:
            raise ValidationError("The QR credential is invalid.") from exc
    else:
        try:
            payload = signing.loads(value, salt="conference.checkin", max_age=60 * 60 * 24 * 30)
        except signing.BadSignature as exc:
            raise ValidationError("This badge is invalid or expired.") from exc
        if not isinstance(payload, dict) or payload.get("conference") != conference.pk:
            raise ValidationError("This badge does not belong to this conference.")
        try:
            badge_id = uuid.UUID(str(payload.get("badge", "")))
        except ValueError as exc:
            raise ValidationError("This badge is invalid.") from exc
    if timezone.now() > conference.ends_at + timedelta(days=30):
        raise ValidationError("Badge access has expired for this conference.")
    registration = Registration.objects.filter(conference=conference, badge_id=badge_id).select_related("attendee", "invoice").first()
    if not registration:
        raise ValidationError("This badge is invalid or has been revoked.")
    return registration


@transaction.atomic
def capture_lead(conference, actor, exhibitor, badge, notes="", follow_up=None):
    exhibitor = Exhibitor.objects.get(pk=exhibitor.pk, conference=conference)
    if actor.pk != exhibitor.owner_id and not exhibitor.representatives.filter(pk=actor.pk).exists():
        raise ValidationError("You are not an authorized exhibitor representative.")
    if not Booth.objects.filter(conference=conference, reserved_by=exhibitor.owner, status=Booth.Status.SOLD).exists():
        raise ValidationError("Your company needs a confirmed booth before capturing leads.")
    registration = resolve_badge(conference, badge)
    if not registration.share_with_exhibitors:
        raise ValidationError("This attendee has not consented to share their details with exhibitors.")
    lead, _ = Lead.objects.update_or_create(
        exhibitor=exhibitor, registration=registration,
        defaults={"captured_by": actor, "notes": notes, "follow_up": follow_up},
    )
    audit(conference, actor, "lead.captured", f"Lead #{lead.pk}")
    return lead


@transaction.atomic
def book_sponsorship(conference, actor, package, data):
    package = SponsorshipPackage.objects.select_for_update().get(pk=package.pk, conference=conference)
    if package.sponsor_set.count() >= package.slots:
        raise ValidationError("This sponsorship package is fully booked.")
    if package.sponsor_set.filter(owner=actor).exists():
        raise ValidationError("You have already booked this package.")
    invoice = create_charge(conference, actor, f"{package.name} sponsorship", package.price)
    sponsor = Sponsor.objects.create(
        conference=conference, owner=actor, package_definition=package, package=package.name,
        name=data["company_name"], contact=data["contact_email"], company_profile=data["company_profile"],
        amount=package.price, deliverables=package.benefits, invoice=invoice,
    )
    notify(conference, actor, "Sponsorship booked", f"{package.name}: review invoice {invoice.number}.")
    audit(conference, actor, "sponsorship.booked", f"Sponsor #{sponsor.pk}")
    return sponsor


def published_sessions(conference):
    publication = ProgrammePublication.objects.filter(conference=conference).first()
    if not conference.programme_published or not publication:
        return []
    return [
        SimpleNamespace(**{
            **item, "starts_at": datetime.fromisoformat(item["starts_at"]),
            "ends_at": datetime.fromisoformat(item["ends_at"]),
        }) for item in publication.sessions
    ]


@transaction.atomic
def toggle_agenda(conference, actor, session):
    Conference.objects.select_for_update().get(pk=conference.pk)
    published = {entry.pk: entry for entry in published_sessions(conference)}
    if session.pk not in published:
        raise ValidationError("This session is not in the published programme.")
    existing = PersonalAgenda.objects.filter(user=actor, session=session)
    if existing.exists():
        existing.delete()
        return False
    if PersonalAgenda.objects.filter(session=session).count() >= session.capacity:
        raise ValidationError("This session's agenda capacity has been reached.")
    chosen = published[session.pk]
    saved = PersonalAgenda.objects.filter(user=actor, session__conference=conference).values_list("session_id", flat=True)
    for session_id in saved:
        other = published.get(session_id)
        if other and chosen.starts_at < other.ends_at and chosen.ends_at > other.starts_at:
            raise ValidationError("This session overlaps another session in your personal agenda.")
    PersonalAgenda.objects.create(user=actor, session=session)
    return True


@transaction.atomic
def session_checkin(conference, actor, session, token):
    session = Session.objects.get(pk=session.pk, conference=conference)
    registration = resolve_badge(conference, token)
    if not registration.checked_in_at or registration.invoice.status != Invoice.Status.PAID:
        raise ValidationError("The attendee must be paid and checked in to the conference first.")
    if SessionAttendance.objects.filter(session=session).count() >= session.capacity:
        raise ValidationError("This session is full.")
    entry, created = SessionAttendance.objects.get_or_create(session=session, registration=registration)
    if not created:
        raise ValidationError("This attendee is already checked in to this session.")
    audit(conference, actor, "session.check_in", f"Attendance #{entry.pk}")


@transaction.atomic
def queue_broadcast(conference, actor, data):
    members = event_memberships(conference).select_related("user")
    if data["audience"] != "all":
        members = members.filter(role=data["audience"])
    count = 0
    for member in members:
        body = data["body"].replace("{{ first_name }}", member.user.first_name).replace("{{ conference }}", conference.name)
        Delivery.objects.create(
            conference=conference, recipient=member.user, channel=data["channel"],
            subject=data["subject"], body=body,
        )
        count += 1
    audit(conference, actor, "communications.queued", f"{count} local {data['channel']} previews")
    return count


@transaction.atomic
def process_demo_outbox(conference, actor):
    if not settings.DEBUG:
        raise ValidationError("Local simulated delivery is disabled outside development.")
    count = 0
    for delivery in Delivery.objects.select_for_update().filter(conference=conference, status="queued")[:1000]:
        delivery.attempts += 1
        delivery.processed_at = timezone.now()
        if delivery.channel == "email" and not delivery.recipient.email:
            delivery.status = "failed"
            delivery.error = "Recipient has no email address. Update their profile and retry."
        else:
            delivery.status = "simulated"
            delivery.error = ""
        delivery.save(update_fields=["attempts", "processed_at", "status", "error"])
        count += 1
    audit(conference, actor, "communications.simulated", f"{count} processed; no messages sent")
    return count


def analyze_submission(submission):
    text = submission.abstract
    sentences = re.split(r"(?<=[.!?])\s+", text)
    checks = [
        f"Word count: {len(text.split())} / {submission.conference.word_limit}",
        "Consent recorded" if submission.consent else "Consent missing",
        "Methodology terms found" if re.search(r"\b(method|methods|methodology|interviews|survey|analysis)\b", text, re.I) else "No methodology terms detected; human inspection suggested",
    ]
    similar = []
    for other in Submission.objects.filter(conference=submission.conference).exclude(pk=submission.pk).exclude(status="draft")[:500]:
        ratio = SequenceMatcher(None, text.lower(), other.abstract.lower(), autojunk=False).ratio()
        if ratio >= .8:
            similar.append({"submission": other, "percent": round(ratio * 100)})
    return {"summary": " ".join(sentences[:2]), "checks": checks, "similar": sorted(similar, key=lambda x: -x["percent"])[:5]}


def reviewer_recommendations(conference, submission):
    words = set(re.findall(r"[a-z]{3,}", f"{submission.track} {submission.keywords}".lower()))
    candidates = []
    for member in event_memberships(conference).filter(role="reviewer").select_related("user"):
        if member.user_id == submission.author_id:
            continue
        profile = ParticipantProfile.objects.filter(conference=conference, user=member.user).first()
        expertise = set(re.findall(r"[a-z]{3,}", profile.expertise.lower())) if profile else set()
        workload = ReviewAssignment.objects.filter(
            submission__conference=conference, reviewer=member.user, completed_at__isnull=True
        ).count()
        if submission.assignments.filter(reviewer=member.user, conflict=True).exists():
            continue
        candidates.append({"user": member.user, "matched": len(words & expertise), "workload": workload})
    return sorted(candidates, key=lambda item: (-item["matched"], item["workload"], item["user"].pk))[:5]


def assistant_answer(conference, role, question):
    text = question.lower()
    if any(word in text for word in ("payment", "revenue", "invoice", "finance")):
        if role not in {"admin", "finance"}:
            raise ValidationError("Your role cannot query financial records.")
        query = Invoice.objects.filter(conference=conference)
        totals = query.aggregate(paid=Sum("paid_amount"), refunded=Sum("refunded_amount"), total=Sum("amount"))
        net = (totals["paid"] or 0) - (totals["refunded"] or 0)
        outstanding = sum((invoice.balance for invoice in query), Decimal("0"))
        return f"Recorded net payments: {conference.currency} {net:,.2f}. Outstanding: {conference.currency} {outstanding:,.2f}. All sandbox or demo records."
    if any(word in text for word in ("abstract", "review", "submission")):
        if role not in {"admin", "manager", "chair"}:
            raise ValidationError("Your role cannot query conference-wide review records.")
        pending = Submission.objects.filter(conference=conference, status="submitted").count()
        overdue = ReviewAssignment.objects.filter(submission__conference=conference, completed_at__isnull=True, deadline__lt=timezone.now()).count()
        return f"{pending} submitted abstracts await assignment/screening. There are {overdue} overdue reviews."
    if any(word in text for word in ("attendee", "registration", "check-in", "check in")):
        if role not in {"admin", "manager", "staff"}:
            raise ValidationError("Your role cannot query conference-wide attendance.")
        query = Registration.objects.filter(conference=conference)
        return f"{query.count()} registrations; {query.filter(checked_in_at__isnull=False).count()} attendees checked in."
    return "Local assistant supports questions about registrations/check-in, abstracts/reviews, and payments/revenue. It uses deterministic queries, not a language model."
