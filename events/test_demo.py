import io
import json
import tempfile
import uuid
import zipfile
from datetime import timedelta
from decimal import Decimal
from xml.etree import ElementTree

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from accounts.models import Membership
from . import demo_services as actions
from . import exports, integrations, qr, services
from .configuration import validate_answers
from .models import (
    Attachment, Booth, Conference, Delivery, Exhibitor, PromoCode, Session,
    SponsorshipPackage, Submission,
)
from .tests import WorkflowFixture


class ExpandedDemoTests(WorkflowFixture):
    def setUp(self):
        media = tempfile.TemporaryDirectory(prefix="conference-tests-")
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def test_configurable_fields_rubric_and_three_round_journey(self):
        self.event.custom_fields = [
            {"key": "funding", "label": "Funding", "type": "choice", "choices": ["Self-funded", "Grant"]},
            {"key": "reference", "label": "Grant reference", "type": "text", "required": True, "when": {"field": "funding", "equals": "Grant"}},
        ]
        self.event.review_rounds = 3
        self.event.review_rubric = [{"key": "quality", "label": "Quality", "weight": 70}, {"key": "relevance", "label": "Relevance", "weight": 30}]
        self.event.submission_fee = Decimal("250")
        self.event.save()
        with self.assertRaisesMessage(ValidationError, "Grant reference"):
            validate_answers(self.event.custom_fields, {"funding": "Grant"})
        self.assertNotIn("reference", validate_answers(self.event.custom_fields, {"funding": "Self-funded", "reference": "ignored"}))
        self.authenticate("author")
        response = self.client.post(self.url("submission_create"), {
            **self.submission_data(), "custom_funding": "Grant", "custom_reference": "TEST-001", "intent": "submit",
        })
        self.assertEqual(response.status_code, 302)
        submission = Submission.objects.get()
        self.assertEqual(submission.extra_answers["reference"], "TEST-001")
        self.assertEqual(submission.invoice.amount, Decimal("250"))
        for number in range(1, 4):
            assignment = services.assign_review(self.event, self.users["admin"], submission, self.users["reviewer"], number, self.now + timedelta(days=5))
            self.authenticate("reviewer")
            response = self.client.post(self.url("review_edit", assignment_id=assignment.pk), {
                "criterion_quality": 5, "criterion_relevance": 3, "comments": "Strong contribution.", "intent": "finalize",
            })
            self.assertEqual(response.status_code, 302)
            assignment.refresh_from_db()
            self.assertEqual(assignment.score, 4)
        services.record_decision(self.event, self.users["chair"], submission, "accepted", "All three rounds completed")
        self.event.review_rounds = 2
        with self.assertRaisesMessage(ValidationError, "locked"):
            self.event.full_clean()
        self.assertEqual(submission.versions.get().snapshot["schema"][0]["key"], "funding")

    def test_discount_tax_instalments_refunds_and_replay(self):
        self.event.tax_percent = Decimal("16")
        self.event.save()
        PromoCode.objects.create(conference=self.event, code="SAVE20", kind="percent", value=20, usage_limit=1, expires_at=self.now + timedelta(days=1))
        invoice = actions.create_charge(self.event, self.users["author"], "Test fee", Decimal("1000"), "save20")
        self.assertEqual((invoice.discount_amount, invoice.tax_amount, invoice.amount), (Decimal("200"), Decimal("128"), Decimal("928")))
        with self.assertRaisesMessage(ValidationError, "fully used"):
            actions.create_charge(self.event, self.users["author"], "Another", Decimal("1000"), "SAVE20")
        key = uuid.uuid4()
        invoice = actions.transact_sandbox(self.event, self.users["author"], invoice, Decimal("300"), key)
        actions.transact_sandbox(self.event, self.users["author"], invoice, Decimal("300"), key)
        self.assertEqual(invoice.balance, Decimal("628"))
        self.assertEqual(invoice.entries.count(), 1)
        with self.assertRaisesMessage(ValidationError, "different request"):
            actions.transact_sandbox(self.event, self.users["author"], invoice, Decimal("301"), key)
        with self.assertRaisesMessage(ValidationError, "rationale"):
            actions.transact_sandbox(self.event, self.users["finance"], invoice, Decimal("100"), kind="refund")
        invoice = actions.transact_sandbox(self.event, self.users["finance"], invoice, Decimal("100"), note="Adjustment", kind="refund")
        invoice = actions.transact_sandbox(self.event, self.users["author"], invoice, invoice.balance)
        self.assertEqual(invoice.status, "paid")
        invoice = actions.transact_sandbox(self.event, self.users["finance"], invoice, invoice.net_paid, note="Cancelled", kind="refund")
        self.assertEqual((invoice.status, invoice.balance), ("refunded", 0))
        with self.assertRaisesMessage(ValidationError, "closed"):
            actions.transact_sandbox(self.event, self.users["author"], invoice, Decimal("1"))

    @override_settings(DEBUG=True)
    def test_private_upload_authorization_and_type_checks(self):
        self.authenticate("author")
        response = self.client.post(self.url("document_upload"), {
            "title": "Methods", "purpose": "supporting", "file": SimpleUploadedFile("methods.txt", b"Fictional methods"),
        })
        self.assertEqual(response.status_code, 302)
        attachment = Attachment.objects.get()
        response = self.client.get(self.url("document_download", attachment_id=attachment.pk))
        self.assertEqual(b"".join(response.streaming_content), b"Fictional methods")
        self.authenticate("reviewer")
        self.assertEqual(self.client.get(self.url("document_download", attachment_id=attachment.pk)).status_code, 404)
        with self.assertRaisesMessage(ValidationError, "matching"):
            actions.inspect_upload(SimpleUploadedFile("fake.pdf", b"<script>bad</script>"))
        with self.assertRaisesMessage(ValidationError, "10 MB"):
            actions.inspect_upload(SimpleUploadedFile("large.txt", b"x" * (10 * 1024 * 1024 + 1)))
        self.authenticate("author")
        with override_settings(DEBUG=False):
            self.assertEqual(self.client.get(self.url("document_download", attachment_id=attachment.pk)).status_code, 403)

    def test_event_restrictions_cannot_grant_cross_tenant_access(self):
        member = Membership.objects.get(user=self.users["author"], organisation=self.org)
        member.restrict_to_events = True
        member.save()
        self.authenticate("author")
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 404)
        member.conferences.add(self.event, self.other_event)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 200)
        other = reverse("dashboard", kwargs={"conference_id": self.other_event.pk})
        self.assertEqual(self.client.get(other).status_code, 404)
        admin = Membership.objects.get(user=self.users["admin"], organisation=self.org)
        admin.restrict_to_events = True
        admin.save()
        admin.conferences.add(self.event)
        self.authenticate()
        self.assertEqual(self.client.get(self.url("members")).status_code, 403)

    def test_partner_bookings_leads_and_consent_revocation(self):
        company = Exhibitor.objects.create(conference=self.event, owner=self.users["exhibitor"], name="Demo Company", contact_email="company@example.invalid")
        Booth.objects.create(conference=self.event, number="B01", price=100, status="sold", reserved_by=self.users["exhibitor"])
        registration = self.registration()
        payload = f"DSA:{registration.badge_id}"
        with self.assertRaisesMessage(ValidationError, "consented"):
            actions.capture_lead(self.event, self.users["exhibitor"], company, payload)
        registration.share_with_exhibitors = True
        registration.save()
        actions.capture_lead(self.event, self.users["exhibitor"], company, payload, notes="Follow up")
        self.authenticate("exhibitor")
        self.assertContains(self.client.get(self.url("leads", exhibitor_id=company.pk)), "attendee@example.invalid")
        registration.share_with_exhibitors = False
        registration.save()
        self.assertNotContains(self.client.get(self.url("leads", exhibitor_id=company.pk)), "attendee@example.invalid")
        package = SponsorshipPackage.objects.create(conference=self.event, name="Gold", price=1000, benefits="Logo", slots=1)
        sponsor = actions.book_sponsorship(self.event, self.users["exhibitor"], package, {
            "company_name": "Company", "contact_email": "company@example.invalid", "company_profile": "Fictional",
        })
        self.assertEqual(sponsor.invoice.owner, self.users["exhibitor"])
        with self.assertRaisesMessage(ValidationError, "fully booked"):
            actions.book_sponsorship(self.event, self.users["author"], package, {})

    def test_outbox_simulation_failures_and_assistant_permissions(self):
        with override_settings(DEBUG=True):
            services.notify(self.event, self.users["author"], "Received", "Your abstract was received.")
            delivery = Delivery.objects.get()
            self.assertEqual(delivery.status, "queued")
            actions.process_demo_outbox(self.event, self.users["admin"])
            delivery.refresh_from_db()
            self.assertEqual(delivery.status, "simulated")
            self.users["author"].email = ""
            self.users["author"].save()
            services.notify(self.event, self.users["author"], "Reminder", "Complete your review.")
            actions.process_demo_outbox(self.event, self.users["admin"])
            self.assertTrue(Delivery.objects.filter(status="failed", attempts=1).exists())
        with self.assertRaisesMessage(ValidationError, "cannot query"):
            actions.assistant_answer(self.event, "author", "Show payments")
        self.assertIn("registrations", actions.assistant_answer(self.event, "staff", "How many attendees?"))
        with self.assertRaisesMessage(ValidationError, "not configured"):
            integrations.generate_ai_summary(None)

    def test_published_snapshot_stays_immutable_and_calendar_is_valid(self):
        session = Session.objects.create(conference=self.event, title="Original title", description="Abstract body", track="Research", speaker=self.users["author"], room="Hall", starts_at=self.event.starts_at, ends_at=self.event.starts_at + timedelta(hours=1))
        services.publish_programme(self.event, self.users["programme"])
        self.event.refresh_from_db()
        session.title = "Unpublished changed title"
        session.save()
        self.assertEqual(actions.published_sessions(self.event)[0].title, "Original title")
        self.assertTrue(actions.toggle_agenda(self.event, self.users["attendee"], session))
        self.authenticate("attendee")
        response = self.client.get(self.url("programme_export", output="ics") + "?personal=1")
        self.assertIn(b"SUMMARY:Original title", response.content)
        self.assertIn(b"BEGIN:VCALENDAR\r\n", response.content)
        self.assertFalse(actions.toggle_agenda(self.event, self.users["attendee"], session))

    def test_qr_badges_rotate_and_onsite_batch_reports_individual_errors(self):
        registration = self.registration()
        services.pay_sandbox(self.event, self.users["attendee"], registration.invoice)
        payload = f"DSA:{registration.badge_id}"
        self.authenticate("attendee")
        response = self.client.get(self.url("badge_qr", registration_id=registration.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ElementTree.fromstring(response.content).attrib["viewBox"], "0 0 37 37")
        self.authenticate("staff")
        response = self.client.post(self.url("onsite_sync"), json.dumps({"tokens": [payload, "invalid"]}), content_type="application/json")
        self.assertEqual([item["ok"] for item in response.json()["results"]], [True, False])
        for invalid_session in ["abc", {}, [], True, -1, 0]:
            response = self.client.post(self.url("onsite_sync"), json.dumps({"tokens": [payload], "session": invalid_session}), content_type="application/json")
            self.assertEqual(response.status_code, 400)
        self.client.post(self.url("badge_rotate", registration_id=registration.pk))
        with self.assertRaisesMessage(ValidationError, "revoked"):
            actions.resolve_badge(self.event, payload)
        registration.refresh_from_db()
        self.assertEqual(actions.resolve_badge(self.event, f"DSA:{registration.badge_id}"), registration)

    def test_actual_office_and_pdf_export_shapes_and_safe_spreadsheet_cells(self):
        content = exports.xlsx(["Title"], [["=1+1"], ["Nairobi & Accra"], ["研究"]])
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                ElementTree.fromstring(archive.read(name))
            sheet = archive.read("xl/worksheets/sheet1.xml")
            self.assertNotIn(b"<f>", sheet)
            self.assertIn(b"=1+1", sheet)
        with zipfile.ZipFile(io.BytesIO(exports.docx("Programme", ["研究", "A & B"]))) as archive:
            self.assertIn("研究", archive.read("word/document.xml").decode())
            ElementTree.fromstring(archive.read("word/document.xml"))
        data = exports.pdf("Report", ["Line " + str(index) for index in range(100)])
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Count 3", data)
        xref = int(data.split(b"startxref\n")[1].splitlines()[0])
        self.assertEqual(data[xref:xref + 4], b"xref")
        with self.assertRaisesMessage(ValidationError, "Western European"):
            exports.pdf("研究", [])
        self.authenticate("finance")
        response = self.client.get(self.url("report_export", kind="registrations", output="xlsx"))
        self.assertEqual(response.status_code, 403)

    def test_qr_data_placement_and_reed_solomon_syndromes(self):
        payload = "DSA:12345678-1234-5678-1234-567812345678"
        matrix = qr.matrix(payload)
        bits = []
        upward = True
        for right in [28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 5, 3, 1]:
            for y in range(28, -1, -1) if upward else range(29):
                for x in [right, right - 1]:
                    reserved = (
                        (x < 9 and y < 9) or (x >= 21 and y < 9) or (x < 9 and y >= 21)
                        or x == 6 or y == 6 or (20 <= x <= 24 and 20 <= y <= 24)
                    )
                    if not reserved:
                        bits.append(int(matrix[y][x]) ^ int((x + y) % 2 == 0))
            upward = not upward
        stream = "".join(map(str, bits))
        self.assertEqual(len(stream), 567)
        self.assertEqual(int(stream[:4], 2), 4)
        length = int(stream[4:12], 2)
        decoded = bytes(int(stream[index:index + 8], 2) for index in range(12, 12 + length * 8, 8))
        self.assertEqual(decoded.decode(), payload)
        words = [int(stream[index:index + 8], 2) for index in range(0, 560, 8)]
        powers, logs, value = [], {}, 1
        for exponent in range(255):
            powers.append(value)
            logs[value] = exponent
            value <<= 1
            if value & 256:
                value ^= 0x11D
        for root in range(15):
            syndrome = 0
            for word in words:
                syndrome = (powers[(logs[syndrome] + root) % 255] if syndrome else 0) ^ word
            self.assertEqual(syndrome, 0)
        with self.assertRaises(ValueError):
            qr.matrix("x" * 54)

    def test_new_pages_render_and_no_member_privilege_escalation(self):
        self.authenticate()
        for name in [
            "workflow_settings", "members", "member_create", "profile", "speakers", "documents",
            "document_upload", "partner_portal", "exhibitor_edit", "packages", "package_create", "booth_create",
            "promos", "promo_create", "communications", "broadcast", "integration_center", "assistant", "onsite", "audit_log",
        ]:
            with self.subTest(page=name):
                self.assertEqual(self.client.get(self.url(name)).status_code, 200)
        member = Membership.objects.get(user=self.users["admin"], organisation=self.org)
        self.client.post(self.url("member_edit", membership_id=member.pk), {"role": "author"})
        member.refresh_from_db()
        self.assertEqual(member.role, "admin")
        self.authenticate("author")
        for name in ["members", "communications", "workflow_settings", "integration_center", "audit_log"]:
            self.assertEqual(self.client.get(self.url(name)).status_code, 403)

    def test_clone_and_tenant_export_exclude_operational_data_and_badge_secrets(self):
        self.submit()
        registration = self.registration()
        self.authenticate()
        response = self.client.post(self.url("conference_clone"))
        self.assertEqual(response.status_code, 302)
        cloned = Conference.objects.get(name__endswith="(copy)")
        self.assertEqual(cloned.submission_set.count(), 0)
        self.assertEqual(cloned.registration_count, 0)
        self.assertFalse(cloned.programme_published)
        response = self.client.get(self.url("conference_archive"))
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            payload = archive.read("conference-data.json").decode()
            self.assertNotIn(str(registration.badge_id), payload)
            self.assertNotIn('"password"', payload)

    def test_workspace_bootstrap_creates_separate_tenant(self):
        self.authenticate("author")
        response = self.client.post(reverse("workspace_create"), {
            "organisation_name": "New tenant", "name": "First event", "tagline": "New ideas",
            "description": "A new conference", "venue": "Nairobi", "starts_at": self.event.starts_at,
            "ends_at": self.event.ends_at, "submission_deadline": self.event.submission_deadline,
            "capacity": 100, "registration_fee": "0", "currency": "KES", "word_limit": 350, "status": "draft",
        })
        self.assertEqual(response.status_code, 302)
        created = Conference.objects.get(name="First event")
        self.assertNotEqual(created.organisation, self.org)
        self.assertEqual(Membership.objects.get(organisation=created.organisation).role, "admin")
