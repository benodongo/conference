import csv
import io
import json
import uuid
import zipfile
from email.message import EmailMessage

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.forms.models import model_to_dict
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Membership, Organisation
from . import demo_services as actions
from . import exports, integrations, qr, services
from .access import conference_view, event_memberships, permitted
from .demo_forms import (
    AssistantForm, BoothForm, BroadcastForm, ExhibitorForm, LeadForm, MemberCreateForm,
    MembershipForm, PackageForm, ProfileForm, PromoForm, SponsorBookingForm, SponsorPortalForm,
    TransactionForm, UploadForm, WorkflowSettingsForm, WorkspaceForm,
)
from .models import (
    Attachment, AuditEvent, Booth, Conference, Delivery, Exhibitor, Invoice, Lead,
    ParticipantProfile, PaymentEntry, PersonalAgenda, PromoCode, ProgrammePublication,
    Registration, Session, SessionAttendance, Sponsor, SponsorshipPackage, Submission,
)
from .views import apply_action, csv_cell, form_page, report_data, visible_invoices


def records(request, title, description, headers, rows, page="tools", **context):
    return render(request, "events/records.html", {
        "title": title, "description": description, "headers": headers, "rows": rows, "page": page, **context,
    })


def org_admin(request):
    if request.membership.role != "admin" or request.membership.restrict_to_events:
        raise PermissionDenied("Only unrestricted organisation administrators can manage membership.")


@login_required
def workspace_create(request):
    form = WorkspaceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            org = Organisation.objects.create(name=form.cleaned_data["organisation_name"], slug=f"org-{uuid.uuid4().hex}")
            Membership.objects.create(user=request.user, organisation=org, role="admin")
            conference = form.save(commit=False)
            conference.organisation = org
            conference.save()
            services.audit(conference, request.user, "workspace.created", org.name)
        messages.success(request, "Your organisation and first conference are ready.")
        return redirect("dashboard", conference_id=conference.pk)
    return form_page(request, form, "Create an organisation workspace", "Set up your Free organisation and first conference. Choose Draft to keep it private.")


@conference_view("configure")
def workflow_settings(request, conference_id):
    form = WorkflowSettingsForm(request.POST or None, instance=request.conference)
    if request.method == "POST" and form.is_valid():
        form.save()
        services.audit(request.conference, request.user, "workflow.configured", "Branding, form and review configuration saved")
        messages.success(request, "Workflow settings saved.")
        return redirect("workflow_settings", conference_id=conference_id)
    return form_page(request, form, "Branding & workflow settings", "Custom forms and weighted scoring are local, functional features. Review settings lock after the first assignment.", page="settings")


@require_POST
@conference_view("configure")
def conference_clone(request, conference_id):
    source = request.conference
    with transaction.atomic():
        if not source.organisation.has_conference_slot():
            messages.error(request, "Conference limit reached. Review your organisation plan.")
            return redirect("conferences", conference_id=conference_id)
        data = model_to_dict(source, exclude=["id", "registration_count", "programme_published"])
        data.pop("organisation", None)
        data["name"] = f"{source.name[:165]} (copy)"
        data["status"] = "draft"
        cloned = Conference.objects.create(organisation=source.organisation, **data)
        if request.membership.restrict_to_events:
            request.membership.conferences.add(cloned)
        for booth in Booth.objects.filter(conference=source):
            Booth.objects.create(conference=cloned, **model_to_dict(booth, fields=["number", "category", "size", "price", "x", "y"]))
        for package in SponsorshipPackage.objects.filter(conference=source):
            SponsorshipPackage.objects.create(conference=cloned, **model_to_dict(package, fields=["name", "price", "benefits", "slots"]))
        services.audit(cloned, request.user, "conference.cloned", f"Configuration copied from conference #{source.pk}")
    messages.success(request, "Draft conference cloned. Participants, reviews, documents and financial records were not copied.")
    return redirect("conference_edit", conference_id=cloned.pk)


@conference_view()
def members(request, conference_id):
    org_admin(request)
    query = Membership.objects.filter(organisation=request.conference.organisation).select_related("user")
    rows = [{
        "cells": [item.user.username, item.user.get_full_name(), item.get_role_display(),
                  "Active" if item.active else "Expired", "Selected events" if item.restrict_to_events else "All organisation events"],
        "url": reverse("member_edit", args=[conference_id, item.pk]), "action": "Manage",
    } for item in query]
    return records(request, "People & access", "Manage tenant roles, access expiry and event restrictions. Your own administrator grant cannot be edited here.",
                   ["USERNAME", "NAME", "ROLE", "STATUS", "SCOPE"], rows, page="members",
                   create_url=reverse("member_create", args=[conference_id]), create_label="Create member")


@conference_view()
def member_create(request, conference_id):
    org_admin(request)
    form = MemberCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            member = Membership.objects.create(user=user, organisation=request.conference.organisation, role=form.cleaned_data["role"])
            services.audit(request.conference, request.user, "member.created", f"Membership #{member.pk}")
        messages.success(request, "Member created. Share their credentials through your approved secure channel.")
        return redirect("members", conference_id=conference_id)
    return form_page(request, form, "Create member", "The password is hashed. No platform superuser or staff privileges are granted.", page="members")


@conference_view()
def member_edit(request, conference_id, membership_id):
    org_admin(request)
    member = get_object_or_404(Membership, pk=membership_id, organisation=request.conference.organisation)
    form = MembershipForm(request.POST or None, instance=member, organisation=request.conference.organisation)
    if request.method == "POST" and form.is_valid():
        if member.user_id == request.user.pk:
            form.add_error(None, "You cannot change your own administrator grant here.")
        else:
            with transaction.atomic():
                form.save()
                services.audit(request.conference, request.user, "member.updated", f"Membership #{member.pk}")
            messages.success(request, "Membership updated.")
            return redirect("members", conference_id=conference_id)
    return form_page(request, form, f"Access for {member.user.username}", "Revocation and expiry take effect on the next request.", page="members")


@conference_view()
def profile(request, conference_id):
    item = ParticipantProfile.objects.filter(conference=request.conference, user=request.user).first()
    form = ProfileForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.conference, item.user = request.conference, request.user
        item.save()
        services.audit(request.conference, request.user, "profile.updated", f"Profile #{item.pk}")
        messages.success(request, "Your participant / speaker profile was saved.")
        return redirect("profile", conference_id=conference_id)
    return form_page(request, form, "My participant & speaker profile", "Control your biography, speaking confirmation, interests and reviewer expertise.", page="profile")


@conference_view()
def speakers(request, conference_id):
    query = ParticipantProfile.objects.filter(conference=request.conference, publish_profile=True).select_related("user")
    published_ids = [item.speaker_id for item in actions.published_sessions(request.conference)]
    query = query.filter(user_id__in=published_ids)
    return render(request, "events/speakers.html", {"page": "profile", "profiles": query})


def visible_files(request):
    query = Attachment.objects.filter(conference=request.conference).select_related("owner")
    return query if permitted(request.membership.role, "submissions") else query.filter(owner=request.user)


@conference_view()
def documents(request, conference_id):
    rows = [{
        "cells": [item.title, item.get_purpose_display(), item.original_name, f"{item.size:,} bytes", item.scan_status],
        "url": reverse("document_download", args=[conference_id, item.pk]), "action": "Download",
    } for item in visible_files(request)]
    return records(request, "Private document library", "PDF, PNG and UTF-8 text. Demo files are unscanned and never served from a public media URL.",
                   ["TITLE", "PURPOSE", "FILE", "SIZE", "SCAN STATUS"], rows, page="documents",
                   create_url=reverse("document_upload", args=[conference_id]), create_label="Upload document")


@conference_view()
def document_upload(request, conference_id):
    form = UploadForm(request.POST or None, request.FILES or None, conference=request.conference, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            actions.store_upload(request.conference, request.user, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Private demo document uploaded. Malware scanning has not been performed.")
            return redirect("documents", conference_id=conference_id)
    return form_page(request, form, "Upload a private document", "Do not upload real confidential information into this proof of concept.", page="documents")


@conference_view()
def document_download(request, conference_id, attachment_id):
    item = get_object_or_404(visible_files(request), pk=attachment_id)
    if not settings.DEBUG and item.scan_status != "clean":
        raise PermissionDenied("This file is quarantined pending approved malware scanning.")
    services.audit(request.conference, request.user, "file.downloaded", f"Attachment #{item.pk}")
    return FileResponse(item.file.open("rb"), as_attachment=True, filename=item.original_name, content_type="application/octet-stream")


@conference_view()
def partner_portal(request, conference_id):
    companies = Exhibitor.objects.filter(conference=request.conference).filter(
        Q(owner=request.user) | Q(representatives=request.user)
    ).distinct()
    return render(request, "events/partners.html", {
        "page": "partners", "companies": companies,
        "own_profile": Exhibitor.objects.filter(conference=request.conference, owner=request.user).first(),
        "my_booths": Booth.objects.filter(conference=request.conference, reserved_by=request.user),
        "my_sponsors": Sponsor.objects.filter(conference=request.conference, owner=request.user),
        "packages": SponsorshipPackage.objects.filter(conference=request.conference),
    })


@conference_view()
def exhibitor_edit(request, conference_id):
    item = Exhibitor.objects.filter(conference=request.conference, owner=request.user).first()
    form = ExhibitorForm(request.POST or None, instance=item, conference=request.conference)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            item = form.save(commit=False)
            item.conference, item.owner = request.conference, request.user
            item.save()
            form.save_m2m()
            services.audit(request.conference, request.user, "exhibitor.updated", f"Exhibitor #{item.pk}")
        messages.success(request, "Exhibitor profile and authorized representatives saved.")
        return redirect("partner_portal", conference_id=conference_id)
    return form_page(request, form, "My exhibitor company", "Representatives can capture consented leads only when your company has a confirmed booth.", page="partners")


def own_company(request, exhibitor_id):
    return get_object_or_404(
        Exhibitor.objects.filter(conference=request.conference).filter(Q(owner=request.user) | Q(representatives=request.user)).distinct(),
        pk=exhibitor_id,
    )


def visible_leads(company):
    return Lead.objects.filter(exhibitor=company, registration__share_with_exhibitors=True).select_related("registration__attendee")


@conference_view()
def leads(request, conference_id, exhibitor_id):
    company = own_company(request, exhibitor_id)
    rows = [{
        "cells": [item.registration.attendee.get_full_name(), item.registration.attendee.email,
                  item.registration.institution, item.notes, item.follow_up or "Not scheduled"],
    } for item in visible_leads(company)]
    return records(request, f"{company.name}: leads", "Attendee opt-in is rechecked on every view and export.", ["NAME", "EMAIL", "INSTITUTION", "NOTES", "FOLLOW-UP"], rows,
                   page="partners", create_url=reverse("lead_capture", args=[conference_id, company.pk]), create_label="Capture lead",
                   export_url=reverse("leads_export", args=[conference_id, company.pk]))


@conference_view()
def lead_capture(request, conference_id, exhibitor_id):
    company = own_company(request, exhibitor_id)
    form = LeadForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            actions.capture_lead(request.conference, request.user, company, **form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Consented lead saved.")
            return redirect("leads", conference_id=conference_id, exhibitor_id=company.pk)
    return form_page(request, form, "Capture an exhibitor lead", company.name, page="partners")


@conference_view()
def leads_export(request, conference_id, exhibitor_id):
    company = own_company(request, exhibitor_id)
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="consented-leads.csv"'
    writer = csv.writer(response)
    writer.writerow(["Name", "Email", "Institution", "Notes", "Follow-up"])
    for item in visible_leads(company):
        writer.writerow([csv_cell(value) for value in [
            item.registration.attendee.get_full_name(), item.registration.attendee.email,
            item.registration.institution, item.notes, item.follow_up,
        ]])
    services.audit(request.conference, request.user, "leads.exported", f"Exhibitor #{company.pk}")
    return response


@conference_view("exhibition")
def packages(request, conference_id):
    rows = [{
        "cells": [item.name, f"{request.conference.currency} {item.price:,.2f}", item.slots, item.sponsor_set.count(), item.benefits],
        "url": reverse("package_edit", args=[conference_id, item.pk]), "action": "Edit",
    } for item in SponsorshipPackage.objects.filter(conference=request.conference)]
    return records(request, "Sponsorship packages", "Sell packages through the partner portal with capacity limits and invoices.",
                   ["NAME", "PRICE", "SLOTS", "BOOKINGS", "BENEFITS"], rows, page="sponsors",
                   create_url=reverse("package_create", args=[conference_id]), create_label="Create package")


def scoped_form(request, form_class, model, item_id, title, destination, page):
    instance = get_object_or_404(model, pk=item_id, conference=request.conference) if item_id else model(conference=request.conference)
    original_price = getattr(instance, "price", None)
    form = form_class(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        try:
            if isinstance(instance, Booth) and instance.pk and instance.status != "available" and instance.price != original_price:
                raise ValidationError("Do not change the price of an allocated booth; its invoice is already fixed.")
            instance = form.save(commit=False)
            instance.conference = request.conference
            instance.full_clean()
            with transaction.atomic():
                instance.save()
                services.audit(request.conference, request.user, f"{model._meta.model_name}.saved", f"Record #{instance.pk}")
        except ValidationError as exc:
            form.add_error(None, ValidationError(exc.messages))
        else:
            messages.success(request, "Configuration saved.")
            return redirect(destination, conference_id=request.conference.pk)
    return form_page(request, form, title, page=page)


@conference_view("exhibition")
def package_edit(request, conference_id, package_id=None):
    return scoped_form(request, PackageForm, SponsorshipPackage, package_id, "Sponsorship package", "packages", "sponsors")


@conference_view("exhibition")
def booth_edit(request, conference_id, booth_id=None):
    return scoped_form(request, BoothForm, Booth, booth_id, "Exhibition booth & layout", "exhibition", "exhibition")


@conference_view()
def sponsor_book(request, conference_id, package_id):
    package = get_object_or_404(SponsorshipPackage, pk=package_id, conference=request.conference)
    form = SponsorBookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            actions.book_sponsorship(request.conference, request.user, package, form.cleaned_data)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Sponsorship booked. Your invoice is available in My invoices.")
            return redirect("partner_portal", conference_id=conference_id)
    return form_page(request, form, f"Book {package.name} sponsorship", package.benefits, page="partners")


@conference_view()
def sponsor_portal_edit(request, conference_id, sponsor_id):
    sponsor = get_object_or_404(Sponsor, pk=sponsor_id, conference=request.conference, owner=request.user)
    form = SponsorPortalForm(request.POST or None, initial={"company_profile": sponsor.company_profile})
    if request.method == "POST" and form.is_valid():
        sponsor.company_profile = form.cleaned_data["company_profile"]
        sponsor.save(update_fields=["company_profile"])
        services.audit(request.conference, request.user, "sponsor.profile_updated", f"Sponsor #{sponsor.pk}")
        messages.success(request, "Sponsor materials description saved. Use the private library to upload deliverables.")
        return redirect("partner_portal", conference_id=conference_id)
    return form_page(request, form, "My sponsor profile", sponsor.name, page="partners")


@conference_view("finance")
def promos(request, conference_id):
    rows = [{"cells": [item.code, item.kind, item.value, f"{item.used} / {item.usage_limit}", item.expires_at],
             "url": reverse("promo_edit", args=[conference_id, item.pk]), "action": "Edit"}
            for item in PromoCode.objects.filter(conference=request.conference)]
    return records(request, "Promotional codes", "Registration discounts are validated and redeemed transactionally.", ["CODE", "TYPE", "VALUE", "USES", "EXPIRY"],
                   rows, page="finance", create_url=reverse("promo_create", args=[conference_id]), create_label="Create code")


@conference_view("finance")
def promo_edit(request, conference_id, promo_id=None):
    return scoped_form(request, PromoForm, PromoCode, promo_id, "Promotional code", "promos", "finance")


@require_POST
@conference_view()
def invoice_transaction(request, conference_id, invoice_id, kind):
    invoice = get_object_or_404(visible_invoices(request), pk=invoice_id)
    if kind == "refund" and not permitted(request.membership.role, "finance"):
        raise PermissionDenied("Only finance-authorized users can issue refunds.")
    form = TransactionForm(request.POST)
    if form.is_valid():
        apply_action(request, lambda: actions.transact_sandbox(
            request.conference, request.user, invoice, **form.cleaned_data, kind=kind
        ), "Local sandbox transaction recorded; no real money moved.")
    else:
        messages.error(request, "; ".join(f"{key}: {' '.join(value)}" for key, value in form.errors.items()))
    return redirect("invoice_detail", conference_id=conference_id, invoice_id=invoice_id)


@conference_view("configure")
def communications(request, conference_id):
    rows = [{"cells": [item.recipient.username, item.channel, item.subject, item.get_status_display(), item.attempts, item.error],
             "url": reverse("delivery_preview", args=[conference_id, item.pk]), "action": "Preview"}
            for item in Delivery.objects.filter(conference=request.conference).select_related("recipient")[:200]]
    return records(request, "Communications outbox", "Messages persist locally. Simulated processing never sends email or SMS.",
                   ["RECIPIENT", "CHANNEL", "SUBJECT", "STATUS", "ATTEMPTS", "ERROR"], rows, page="communications",
                   create_url=reverse("broadcast", args=[conference_id]), create_label="Compose message",
                   post_url=reverse("outbox_process", args=[conference_id]), post_label="Process local queue")


@conference_view("configure")
def broadcast(request, conference_id):
    form = BroadcastForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        count = actions.queue_broadcast(request.conference, request.user, form.cleaned_data)
        if count:
            messages.success(request, f"{count} personalized previews queued. No messages sent.")
        else:
            messages.warning(request, "No active event members match this audience; no messages queued.")
        return redirect("communications", conference_id=conference_id)
    return form_page(request, form, "Compose conference communication", "Approved email/SMS adapters can replace local simulation later.", page="communications")


@require_POST
@conference_view("configure")
def outbox_process(request, conference_id):
    apply_action(request, lambda: actions.process_demo_outbox(request.conference, request.user), "Local processing completed. Review statuses for individual failures. Nothing was sent externally.")
    return redirect("communications", conference_id=conference_id)


@conference_view("configure")
def delivery_preview(request, conference_id, delivery_id):
    item = get_object_or_404(Delivery, pk=delivery_id, conference=request.conference)
    if request.method == "POST":
        if item.status == "failed":
            item.status, item.error = "queued", ""
            item.save(update_fields=["status", "error"])
            messages.success(request, "Failed delivery requeued for local simulation.")
        else:
            messages.error(request, "Only failed deliveries can be retried.")
        return redirect("communications", conference_id=conference_id)
    if request.GET.get("download") == "1":
        email = EmailMessage()
        email["Subject"], email["From"], email["To"] = item.subject, settings.DEFAULT_FROM_EMAIL, item.recipient.email
        email.set_content(item.body)
        response = HttpResponse(email.as_bytes(), content_type="message/rfc822")
        response["Content-Disposition"] = 'attachment; filename="local-message-preview.eml"'
        return response
    return render(request, "events/delivery.html", {"page": "communications", "delivery": item})


@conference_view()
def integration_center(request, conference_id):
    if not permitted(request.membership.role, "configure"):
        raise PermissionDenied("Integration settings are restricted to conference administrators.")
    return render(request, "events/integrations.html", {"page": "integrations", "integrations": integrations.INTEGRATIONS})


@conference_view()
def assistant(request, conference_id):
    form = AssistantForm(request.POST or None)
    answer = ""
    if request.method == "POST" and form.is_valid():
        try:
            answer = actions.assistant_answer(request.conference, request.membership.role, form.cleaned_data["question"])
            services.audit(request.conference, request.user, "assistant.local_query", "Permission-scoped local summary requested")
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, "events/assistant.html", {"page": "insights", "form": form, "answer": answer})


@conference_view("submissions")
def submission_analysis(request, conference_id, submission_id):
    submission = get_object_or_404(Submission, pk=submission_id, conference=request.conference)
    result = actions.analyze_submission(submission)
    return render(request, "events/analysis.html", {
        "page": "insights", "submission": submission, "analysis": result,
        "recommendations": actions.reviewer_recommendations(request.conference, submission),
    })


@conference_view("registrations")
def onsite(request, conference_id):
    return render(request, "events/onsite.html", {
        "page": "onsite", "sessions": Session.objects.filter(conference=request.conference),
    })


@require_POST
@conference_view("registrations")
def onsite_sync(request, conference_id):
    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON request."}, status=400)
    if not isinstance(body, dict) or not isinstance(body.get("tokens"), list) or not 1 <= len(body["tokens"]) <= 50:
        return JsonResponse({"error": "Send an object containing 1-50 tokens."}, status=400)
    session = None
    session_id = body.get("session")
    if session_id is not None:
        if type(session_id) is not int or session_id < 1:
            return JsonResponse({"error": "Session must be a positive integer."}, status=400)
        session = get_object_or_404(Session, pk=session_id, conference=request.conference)
    results = []
    for token in body["tokens"]:
        if not isinstance(token, str) or not 1 <= len(token) <= 500:
            results.append({"ok": False, "error": "Invalid token."})
            continue
        try:
            if session:
                actions.session_checkin(request.conference, request.user, session, token)
            else:
                services.check_in(request.conference, request.user, actions.resolve_badge(request.conference, token))
        except ValidationError as exc:
            results.append({"ok": False, "error": " ".join(exc.messages)})
        else:
            results.append({"ok": True, "message": "Check-in recorded."})
    return JsonResponse({"results": results})


@conference_view()
def badge_qr(request, conference_id, registration_id):
    query = Registration.objects.filter(conference=request.conference)
    if not permitted(request.membership.role, "registrations"):
        query = query.filter(attendee=request.user)
    item = get_object_or_404(query, pk=registration_id)
    response = HttpResponse(qr.svg(f"DSA:{item.badge_id}"), content_type="image/svg+xml")
    response["Cache-Control"] = "private, no-store"
    return response


@require_POST
@conference_view()
def badge_rotate(request, conference_id, registration_id):
    query = Registration.objects.filter(conference=request.conference)
    if not permitted(request.membership.role, "registrations"):
        query = query.filter(attendee=request.user)
    registration = get_object_or_404(query, pk=registration_id)
    registration.badge_id = uuid.uuid4()
    registration.save(update_fields=["badge_id"])
    services.audit(request.conference, request.user, "badge.revoked", f"Registration #{registration.pk}: replacement issued")
    messages.success(request, "Old QR and signed credentials revoked. Use the new badge.")
    return redirect("badge", conference_id=conference_id, registration_id=registration_id)


@require_POST
@conference_view()
def agenda_toggle(request, conference_id, session_id):
    session = get_object_or_404(Session, pk=session_id, conference=request.conference)
    apply_action(request, lambda: actions.toggle_agenda(request.conference, request.user, session), "Personal agenda updated.")
    return redirect("programme", conference_id=conference_id)


def attachment_response(data, content_type, filename):
    response = HttpResponse(data, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@conference_view()
def programme_export(request, conference_id, output):
    sessions = actions.published_sessions(request.conference)
    if request.GET.get("personal") == "1":
        saved = set(PersonalAgenda.objects.filter(user=request.user, session__conference=request.conference).values_list("session_id", flat=True))
        sessions = [item for item in sessions if item.pk in saved]
    if output == "ics":
        return attachment_response(exports.calendar(request.conference, sessions), "text/calendar; charset=utf-8", "conference-programme.ics")
    paragraphs = []
    for item in sessions:
        paragraphs.extend([item.title, f"{item.starts_at:%d %b %Y %H:%M} | {item.room}", item.speaker_names, item.description, ""])
    if output == "docx":
        return attachment_response(exports.docx(request.conference.name, paragraphs), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "conference-proceedings.docx")
    if output == "pdf":
        try:
            data = exports.pdf(request.conference.name, paragraphs)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("programme", conference_id=conference_id)
        return attachment_response(data, "application/pdf", "conference-programme.pdf")
    raise PermissionDenied("Unsupported programme export.")


@conference_view("reports")
def report_export(request, conference_id, kind, output):
    header, rows = report_data(request, kind)
    if output == "xlsx":
        data = exports.xlsx(header, rows)
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif output == "docx":
        data = exports.docx(f"{kind.title()} report", [" | ".join(header), *[" | ".join(str(value or "") for value in row) for row in rows]])
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif output == "pdf":
        try:
            data = exports.pdf(f"{kind.title()} report", [" | ".join(header), *[" | ".join(str(value or "") for value in row) for row in rows]])
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return redirect("reports", conference_id=conference_id)
        content_type = "application/pdf"
    else:
        raise PermissionDenied("Unsupported report format.")
    services.audit(request.conference, request.user, "report.exported", f"{kind}.{output}")
    return attachment_response(data, content_type, f"{kind}.{output}")


@conference_view("configure")
def conference_archive(request, conference_id):
    domain_models = [Submission, Registration, Invoice, Sponsor, SponsorshipPackage, Booth, Exhibitor, ParticipantProfile]
    payload = {"conference": model_to_dict(request.conference)}
    for model in domain_models:
        fields = [field.name for field in model._meta.concrete_fields if field.name != "badge_id"]
        payload[model._meta.model_name] = list(model.objects.filter(conference=request.conference).values(*fields))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("conference-data.json", json.dumps(payload, cls=DjangoJSONEncoder, indent=2))
        archive.writestr("README.txt", "Conference data export for demonstration, not an encrypted disaster-recovery backup. Passwords, keys and private file contents are excluded.")
    services.audit(request.conference, request.user, "conference.exported", "Structured local data archive; secrets excluded")
    return attachment_response(buffer.getvalue(), "application/zip", f"conference-{conference_id}-data.zip")


@conference_view("audit")
def audit_log(request, conference_id):
    return records(request, "Audit trail", "Latest 200 business actions. Credentials and private content are not recorded here.",
                   ["TIME", "ACTOR", "ACTION", "DETAIL"],
                   [{"cells": [item.created_at, item.actor.username if item.actor else "System", item.action, item.detail]}
                    for item in AuditEvent.objects.filter(conference=request.conference).select_related("actor")[:200]], page="audit")


@require_POST
@conference_view()
def submission_withdraw(request, conference_id, submission_id):
    with transaction.atomic():
        item = get_object_or_404(Submission.objects.select_for_update(), pk=submission_id, conference=request.conference, author=request.user)
        if item.status in {"accepted", "withdrawn", "rejected"}:
            messages.error(request, "This submission cannot be withdrawn at its current stage.")
        else:
            item.status = Submission.Status.WITHDRAWN
            item.save(update_fields=["status"])
            services.audit(request.conference, request.user, "submission.withdrawn", f"Submission #{item.pk}")
            messages.success(request, "Submission withdrawn. Existing versions and reviews are preserved.")
    return redirect("submission_detail", conference_id=conference_id, submission_id=submission_id)
