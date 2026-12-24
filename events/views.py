import csv

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, F, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Membership, Organisation
from . import services
from .access import conference_view, conferences_for, permitted
from .demo_services import published_sessions, resolve_badge
from .forms import (
    AssignmentForm, CheckInForm, ConferenceForm, DecisionForm, RegistrationForm, ReviewForm,
    ScheduleForm, SignupForm, SponsorForm, SubmissionForm,
)
from .models import (
    AuditEvent, Booth, Conference, Invoice, Notification, Registration,
    ReviewAssignment, Session, Sponsor, Submission,
)


def form_page(request, form, title, description="", **context):
    return render(request, "events/form.html", {
        "form": form, "title": title, "description": description, **context,
    })


def apply_action(request, action, success):
    try:
        action()
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return False
    messages.success(request, success)
    return True


def visible_submissions(request):
    query = Submission.objects.filter(conference=request.conference).select_related("author")
    if permitted(request.membership.role, "submissions"):
        return query
    if request.membership.role == Membership.Role.REVIEWER:
        return query.filter(
            Q(author=request.user) | Q(
                assignments__reviewer=request.user, assignments__version=F("version"), status=Submission.Status.REVIEW
            )
        ).distinct()
    return query.filter(author=request.user)


def home(request):
    if not request.user.is_authenticated:
        return render(request, "events/landing.html", {"limits": Organisation.LIMITS})
    conference = conferences_for(request.user).first()
    if conference:
        return redirect("dashboard", conference_id=conference.pk)
    return render(request, "events/welcome.html", {
        "public_events": Conference.objects.exclude(status=Conference.Status.DRAFT),
    })


@conference_view()
def dashboard(request, conference_id):
    conference = request.conference
    all_submissions = Submission.objects.filter(conference=conference)
    registrations = Registration.objects.filter(conference=conference)
    assignments = ReviewAssignment.objects.filter(submission__conference=conference)
    booths = Booth.objects.filter(conference=conference)
    review_count = assignments.count()
    completed = assignments.filter(completed_at__isnull=False, conflict=False).count()
    total = all_submissions.count()
    distribution = []
    for status, label in [
        ("submitted", "Submitted"), ("review", "In review"), ("accepted", "Accepted"),
        ("revision", "Revisions"), ("rejected", "Rejected"), ("draft", "Draft"),
    ]:
        count = all_submissions.filter(status=status).count()
        distribution.append({"label": label, "count": count, "percent": round(count / total * 100) if total else 0, "status": status})
    return render(request, "events/dashboard.html", {
        "page": "dashboard", "registration_total": registrations.count(),
        "submission_total": total, "accepted_total": all_submissions.filter(status="accepted").count(),
        "booths_total": booths.count(), "booths_sold": booths.filter(status="sold").count(),
        "review_percent": round(completed / review_count * 100) if review_count else 0,
        "reviews_completed": completed, "reviews_total": review_count,
        "checked_in": registrations.filter(checked_in_at__isnull=False).count(),
        "recent_submissions": visible_submissions(request)[:5],
        "distribution": distribution,
        "today": timezone.localdate(),
    })


def organiser_signup(request):
    if request.user.is_authenticated:
        return redirect("workspace_create")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("workspace_create")
    return form_page(request, form, "Create your organiser account",
                     "Step 1 of 2 · Next, set up your organisation and first conference on Free.")


@conference_view("configure")
@require_POST
def request_quote(request, conference_id):
    if request.membership.role != Membership.Role.ADMIN or request.membership.restrict_to_events:
        raise PermissionDenied
    if not request.user.email:
        messages.error(request, "Add an email address through your platform administrator before requesting a quote.")
    else:
        requested = Organisation.objects.filter(
            pk=request.conference.organisation_id, plan=Organisation.Plan.FREE, quote_requested_at=None,
        ).update(quote_email=request.user.email, quote_requested_at=timezone.now())
        if requested:
            messages.success(request, "Pro quote requested. Your plan stays Free until manual approval.")
        else:
            messages.info(request, "A quote is already pending or Pro is active.")
    return redirect("conferences", conference_id=conference_id)


@conference_view()
def conferences(request, conference_id):
    org = request.conference.organisation
    used = org.conference_set.count()
    return render(request, "events/conferences.html", {
        "page": "conferences",
        "conferences": conferences_for(request.user).filter(organisation=org),
        "org": org, "used": used, "at_limit": used >= org.conference_limit,
        "limits": Organisation.LIMITS,
    })


@conference_view("configure")
def conference_edit(request, conference_id, new=False):
    org = request.conference.organisation
    if new and request.method == "GET" and org.conference_set.count() >= org.conference_limit:
        messages.info(request, "Conference limit reached. Review your organisation plan.")
        return redirect("conferences", conference_id=conference_id)
    instance = None if new else request.conference
    form = ConferenceForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if new and not request.conference.organisation.has_conference_slot():
                messages.error(request, "Conference limit reached. Review your organisation plan.")
                return redirect("conferences", conference_id=conference_id)
            event = form.save(commit=False)
            event.organisation = request.conference.organisation
            event.save()
            if request.membership.restrict_to_events:
                request.membership.conferences.add(event)
            services.audit(event, request.user, "conference.saved", event.name)
        messages.success(request, "Conference configuration saved.")
        return redirect("dashboard", conference_id=event.pk)
    return form_page(request, form, "Create conference" if new else "Conference settings", "Dates and deadlines use Africa/Nairobi time.", page="conferences")


def public_event(request, conference_id):
    conference = get_object_or_404(Conference.objects.exclude(status="draft"), pk=conference_id)
    return render(request, "events/public.html", {
        "public_conference": conference,
        "sessions": published_sessions(conference),
    })


def signup(request, conference_id):
    conference = get_object_or_404(Conference, pk=conference_id, status=Conference.Status.OPEN)
    if request.user.is_authenticated:
        if request.method == "POST":
            Membership.objects.get_or_create(
                user=request.user, organisation=conference.organisation, defaults={"role": "author"}
            )
            return redirect("dashboard", conference_id=conference.pk)
        return render(request, "events/join.html", {"public_conference": conference})
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            Membership.objects.create(user=user, organisation=conference.organisation, role="author")
        login(request, user)
        return redirect("dashboard", conference_id=conference.pk)
    return form_page(request, form, "Join the conference", conference.name, public_conference=conference)


@conference_view()
def submissions(request, conference_id):
    query = visible_submissions(request)
    search = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")
    if search:
        query = query.filter(Q(title__icontains=search) | Q(track__icontains=search))
    if status:
        query = query.filter(status=status)
    results = Paginator(query, 25).get_page(request.GET.get("p"))
    return render(request, "events/submissions.html", {
        "page": "submissions", "submissions": results, "results": results, "search": search,
        "selected_status": status, "statuses": Submission.Status.choices,
    })


@conference_view()
def submission_edit(request, conference_id, submission_id=None):
    submission = get_object_or_404(
        Submission, pk=submission_id, conference=request.conference, author=request.user
    ) if submission_id else None
    form = SubmissionForm(request.POST or None, instance=submission, conference=request.conference)
    if request.method == "POST" and form.is_valid():
        try:
            result = services.save_submission(
                request.conference, request.user, form.cleaned_data, existing=submission,
                finalize=request.POST.get("intent") == "submit",
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Abstract submitted." if result.status == "submitted" else "Draft saved.")
            return redirect("submission_detail", conference_id=conference_id, submission_id=result.pk)
    return form_page(
        request, form, "Edit abstract" if submission else "New abstract",
        f"Maximum {request.conference.word_limit} words. Save a draft or submit for review.",
        page="submissions", submission_form=True,
    )


@conference_view()
def submission_detail(request, conference_id, submission_id):
    submission = get_object_or_404(visible_submissions(request), pk=submission_id)
    is_committee = permitted(request.membership.role, "submissions")
    blind = request.membership.role == "reviewer" and submission.author != request.user and request.conference.review_model == "double"
    assignments = submission.assignments.select_related("reviewer") if is_committee else []
    return render(request, "events/submission_detail.html", {
        "page": "submissions", "submission": submission, "blind": blind,
        "assignments": assignments,
        "average": submission.assignments.filter(conflict=False, completed_at__isnull=False).aggregate(score=Avg("score"))["score"] if is_committee else None,
        "decisions": submission.decisions.all() if is_committee or submission.author == request.user else [],
        "can_edit": submission.author == request.user and submission.status in {"draft", "submitted", "revision"},
        "session": Session.objects.filter(submission=submission).first() if is_committee else None,
    })


@conference_view("submissions")
def assignment_create(request, conference_id, submission_id):
    submission = get_object_or_404(Submission, pk=submission_id, conference=request.conference)
    form = AssignmentForm(request.POST or None, conference=request.conference, initial={"reviewer": request.GET.get("reviewer")})
    if request.method == "POST" and form.is_valid():
        try:
            services.assign_review(request.conference, request.user, submission, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Reviewer assigned and notified.")
            return redirect("submission_detail", conference_id=conference_id, submission_id=submission_id)
    return form_page(request, form, "Assign reviewer", submission.title, page="submissions")


@conference_view()
def reviews(request, conference_id):
    query = ReviewAssignment.objects.filter(submission__conference=request.conference, reviewer=request.user).select_related("submission")
    return render(request, "events/reviews.html", {"page": "reviews", "assignments": query})


@conference_view()
def review_edit(request, conference_id, assignment_id):
    assignment = get_object_or_404(
        ReviewAssignment.objects.select_related("submission"), pk=assignment_id,
        submission__conference=request.conference, reviewer=request.user,
    )
    form = ReviewForm(request.POST or None, instance=assignment)
    if request.method == "POST" and form.is_valid():
        try:
            services.complete_review(
                request.conference, request.user, assignment, form.cleaned_data, request.POST.get("intent") == "finalize"
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Review saved.")
            return redirect("reviews", conference_id=conference_id)
    version = get_object_or_404(assignment.submission.versions, number=assignment.version)
    review_copy = {**version.snapshot, "pk": assignment.submission_id}
    return form_page(
        request, form, f"Review #{assignment.submission_id} / round {assignment.round_number}",
        "Structured author fields follow the configured review model. Scores remain human assessments.",
        page="reviews", review_form=True, abstract=review_copy,
        review_author=assignment.submission.author if request.conference.review_model != "double" else None,
    )


@conference_view("decide")
def decision_create(request, conference_id, submission_id):
    submission = get_object_or_404(Submission, pk=submission_id, conference=request.conference)
    form = DecisionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.record_decision(request.conference, request.user, submission, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Committee decision recorded. The author has been notified.")
            return redirect("submission_detail", conference_id=conference_id, submission_id=submission_id)
    return form_page(request, form, "Committee decision", submission.title, page="submissions")


@require_POST
@conference_view("programme")
def convert_submission(request, conference_id, submission_id):
    submission = get_object_or_404(Submission, pk=submission_id, conference=request.conference)
    apply_action(request, lambda: services.convert_to_session(request.conference, request.user, submission), "Accepted abstract linked to the programme.")
    return redirect("programme", conference_id=conference_id)


@conference_view()
def programme(request, conference_id):
    can_manage = permitted(request.membership.role, "programme")
    sessions = Session.objects.filter(conference=request.conference).select_related("speaker")
    if not can_manage:
        sessions = published_sessions(request.conference) if request.conference.programme_published else sessions.filter(speaker=request.user)
    from .models import PersonalAgenda
    return render(request, "events/programme.html", {
        "page": "programme", "sessions": sessions,
        "saved_session_ids": set(PersonalAgenda.objects.filter(user=request.user, session__conference=request.conference).values_list("session_id", flat=True)),
    })


@conference_view("programme")
def session_edit(request, conference_id, session_id):
    session = get_object_or_404(Session, pk=session_id, conference=request.conference)
    form = ScheduleForm(request.POST or None, instance=session)
    if request.method == "POST" and form.is_valid():
        try:
            services.schedule_session(request.conference, request.user, session, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Session scheduled.")
            return redirect("programme", conference_id=conference_id)
    return form_page(request, form, "Schedule session", session.title, page="programme")


@require_POST
@conference_view("programme")
def programme_publish(request, conference_id):
    apply_action(request, lambda: services.publish_programme(request.conference, request.user), "Programme published to the public event page.")
    return redirect("programme", conference_id=conference_id)


@conference_view()
def attendees(request, conference_id):
    can_manage = permitted(request.membership.role, "registrations")
    query = Registration.objects.filter(conference=request.conference).select_related("attendee", "invoice")
    if not can_manage:
        query = query.filter(attendee=request.user)
    search = request.GET.get("q", "").strip()
    if search:
        query = query.filter(Q(attendee__first_name__icontains=search) | Q(attendee__last_name__icontains=search) | Q(institution__icontains=search))
    results = Paginator(query, 25).get_page(request.GET.get("p"))
    return render(request, "events/attendees.html", {
        "page": "attendees", "registrations": results, "results": results, "search": search,
    })


@conference_view()
def registration_create(request, conference_id):
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            registration = services.register_attendee(request.conference, request.user, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "You are registered. Your confirmation is in the notification centre.")
            return redirect("invoice_detail", conference_id=conference_id, invoice_id=registration.invoice_id)
    return form_page(request, form, "Register for the conference", f"Registration fee: {request.conference.currency} {request.conference.registration_fee:,.2f}", page="attendees")


@require_POST
@conference_view("registrations")
def attendee_checkin(request, conference_id, registration_id):
    registration = get_object_or_404(Registration, pk=registration_id, conference=request.conference)
    apply_action(request, lambda: services.check_in(request.conference, request.user, registration), "Attendee checked in.")
    return redirect("attendees", conference_id=conference_id)


@conference_view("registrations")
def checkin_token(request, conference_id):
    form = CheckInForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            registration = resolve_badge(request.conference, form.cleaned_data["token"])
            services.check_in(request.conference, request.user, registration)
        except (signing.BadSignature, ValidationError) as exc:
            form.add_error(None, "Invalid or expired badge." if isinstance(exc, signing.BadSignature) else exc)
        else:
            messages.success(request, "Badge verified and attendee checked in.")
            return redirect("attendees", conference_id=conference_id)
    return form_page(request, form, "Verify a badge", "Paste a signed token or scan a DSA QR credential using a USB scanner. The on-site desk also supports compatible browser cameras.", page="attendees")


@conference_view()
def badge(request, conference_id, registration_id):
    query = Registration.objects.filter(conference=request.conference).select_related("attendee")
    if not permitted(request.membership.role, "registrations"):
        query = query.filter(attendee=request.user)
    registration = get_object_or_404(query, pk=registration_id)
    return render(request, "events/badge.html", {
        "registration": registration, "token": services.badge_token(registration), "page": "attendees",
    })


@conference_view()
def exhibition(request, conference_id):
    return render(request, "events/exhibition.html", {
        "page": "exhibition", "booths": Booth.objects.filter(conference=request.conference).select_related("reserved_by"),
    })


@require_POST
@conference_view()
def booth_reserve(request, conference_id, booth_id):
    booth = get_object_or_404(Booth, pk=booth_id, conference=request.conference)
    try:
        invoice = services.reserve_booth(request.conference, request.user, booth)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("exhibition", conference_id=conference_id)
    messages.success(request, "Booth reserved for 30 minutes. Complete sandbox payment to confirm.")
    return redirect("invoice_detail", conference_id=conference_id, invoice_id=invoice.pk)


@conference_view("exhibition")
def sponsors(request, conference_id):
    return render(request, "events/sponsors.html", {
        "page": "sponsors", "sponsors": Sponsor.objects.filter(conference=request.conference),
    })


@conference_view("exhibition")
def sponsor_edit(request, conference_id, sponsor_id=None):
    sponsor = get_object_or_404(Sponsor, pk=sponsor_id, conference=request.conference) if sponsor_id else None
    form = SponsorForm(request.POST or None, instance=sponsor)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            sponsor = form.save(commit=False)
            sponsor.conference = request.conference
            sponsor.save()
            services.audit(request.conference, request.user, "sponsor.saved", f"Sponsor #{sponsor.pk}")
        messages.success(request, "Sponsorship saved.")
        return redirect("sponsors", conference_id=conference_id)
    return form_page(request, form, "Sponsorship details", "Track packages, commitments and fulfilment.", page="sponsors")


def visible_invoices(request):
    query = Invoice.objects.filter(conference=request.conference).select_related("owner")
    return query if permitted(request.membership.role, "finance") else query.filter(owner=request.user)


@conference_view()
def finance(request, conference_id):
    query = visible_invoices(request)
    results = Paginator(query, 25).get_page(request.GET.get("p"))
    return render(request, "events/finance.html", {
        "page": "finance", "invoices": results, "results": results,
        "paid_total": sum(item.net_paid for item in query),
        "pending_total": sum(item.balance for item in query),
    })


@conference_view()
def invoice_detail(request, conference_id, invoice_id):
    invoice = get_object_or_404(visible_invoices(request), pk=invoice_id)
    from .demo_forms import TransactionForm
    return render(request, "events/invoice.html", {
        "page": "finance", "invoice": invoice, "sandbox_enabled": settings.SANDBOX_PAYMENTS,
        "payment_form": TransactionForm(initial={"amount": invoice.balance}),
        "refund_form": TransactionForm(initial={"amount": invoice.net_paid}),
        "entries": invoice.entries.select_related("actor"),
    })


@require_POST
@conference_view()
def invoice_pay(request, conference_id, invoice_id):
    invoice = get_object_or_404(visible_invoices(request), pk=invoice_id)
    apply_action(request, lambda: services.pay_sandbox(request.conference, request.user, invoice), "Sandbox payment recorded. No real money was charged.")
    return redirect("invoice_detail", conference_id=conference_id, invoice_id=invoice_id)


@conference_view()
def notifications(request, conference_id):
    query = Notification.objects.filter(conference=request.conference, recipient=request.user)
    if request.method == "POST":
        query.filter(read_at__isnull=True).update(read_at=timezone.now())
        messages.success(request, "Notifications marked as read.")
        return redirect("notifications", conference_id=conference_id)
    return render(request, "events/notifications.html", {"page": "notifications", "notifications": query})


@conference_view("reports")
def reports(request, conference_id):
    return render(request, "events/reports.html", {"page": "reports"})


def csv_cell(value):
    text = str(value if value is not None else "")
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


def report_data(request, kind):
    role = request.membership.role
    if kind == "submissions" and permitted(role, "submissions"):
        header = ["ID", "Title", "Category", "Track", "Status", "Country"]
        rows = Submission.objects.filter(conference=request.conference).values_list("pk", "title", "category", "track", "status", "country")
    elif kind == "registrations" and permitted(role, "registrations"):
        header = ["ID", "Name", "Email", "Institution", "Checked in"]
        rows = Registration.objects.filter(conference=request.conference).values_list("pk", "attendee__username", "attendee__email", "institution", "checked_in_at")
    elif kind == "finance" and permitted(role, "finance"):
        header = ["ID", "Description", "Amount", "Currency", "Status", "Paid", "Refunded", "Balance", "Transaction"]
        rows = [(item.pk, item.description, item.amount, request.conference.currency, item.status,
                 item.paid_amount, item.refunded_amount, item.balance, item.transaction_reference)
                for item in Invoice.objects.filter(conference=request.conference)]
    else:
        raise PermissionDenied("This report is not available for your role.")
    return header, list(rows)


@conference_view("reports")
def export_csv(request, conference_id, kind):
    header, rows = report_data(request, kind)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{kind}-{conference_id}.csv"'
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(value) for value in row])
    services.audit(request.conference, request.user, "report.exported", kind)
    return response


@conference_view("submissions")
def insights(request, conference_id):
    query = Submission.objects.filter(conference=request.conference)
    tracks = query.values("track").annotate(total=Count("pk")).order_by("-total")
    short_abstracts = [s for s in query if len(s.abstract.split()) < 50]
    return render(request, "events/insights.html", {
        "page": "insights", "tracks": tracks, "short_abstracts": short_abstracts,
        "awaiting_review": query.filter(status="submitted").count(),
        "overdue_reviews": ReviewAssignment.objects.filter(
            submission__conference=request.conference, deadline__lt=timezone.now(), completed_at__isnull=True
        ).count(),
    })
