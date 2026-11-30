from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, Organisation, User
from events import demo_services, exports, services
from events.models import (
    Attachment, Booth, Conference, Delivery, Exhibitor, Invoice, Notification, ParticipantProfile,
    PaymentEntry, PromoCode, Sponsor, SponsorshipPackage,
)


class Command(BaseCommand):
    help = "Add extended fictional demo fixtures without resetting users, passwords or existing workflows."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo upgrades are available only in development.")
        org = Organisation.objects.filter(slug="dsa-demo").first()
        if not org:
            raise CommandError("Run seed_demo before upgrade_demo.")
        event = Conference.objects.filter(organisation=org).order_by("pk").first()
        actor = User.objects.filter(username="demo.admin", memberships__organisation=org).first()
        if not event or not actor:
            raise CommandError("The original demo conference and administrator are required.")
        for invoice in Invoice.objects.filter(conference=event, paid_amount__gt=0, entries__isnull=True):
            PaymentEntry.objects.create(
                invoice=invoice, actor=actor, kind="payment", amount=invoice.paid_amount,
                note="Opening fictional demo balance",
            )
        for index, booth in enumerate(Booth.objects.filter(conference=event)):
            if booth.x == 10 and booth.y == 10:
                booth.x, booth.y = 50 + index % 5 * 180, 150 + index // 5 * 145
                booth.save(update_fields=["x", "y"])
        package_definitions = {}
        for name, price in [("Platinum", "2500000"), ("Gold", "1500000"), ("Silver", "750000"), ("Bronze", "350000")]:
            package, _ = SponsorshipPackage.objects.get_or_create(
                conference=event, name=name,
                defaults={"price": Decimal(price), "slots": 5, "benefits": "Logo on conference materials\nExhibition presence\nProgramme acknowledgement"},
            )
            package_definitions[name] = package
        exhibitor = User.objects.filter(username="demo.exhibitor", memberships__organisation=org).first()
        if exhibitor:
            Exhibitor.objects.get_or_create(
                conference=event, owner=exhibitor,
                defaults={"name": "Ubuntu Innovation Group", "description": "A fictional innovation partner connecting people, ideas and practical research.", "contact_email": exhibitor.email},
            )
            sponsor = Sponsor.objects.filter(conference=event, owner__isnull=True).first()
            if sponsor:
                sponsor.owner = exhibitor
                sponsor.company_profile = "Fictional sponsor profile. Upload brand deliverables through the private document library."
                sponsor.save(update_fields=["owner", "company_profile"])
        for sponsor in Sponsor.objects.filter(conference=event, package_definition__isnull=True):
            if sponsor.package in package_definitions:
                sponsor.package_definition = package_definitions[sponsor.package]
                sponsor.save(update_fields=["package_definition"])
        speaker_ids = set(event.session_set.values_list("speaker_id", flat=True))
        reviewers = Membership.objects.filter(organisation=org, role="reviewer").values_list("user_id", flat=True)
        for user in User.objects.filter(pk__in=speaker_ids | set(reviewers)):
            ParticipantProfile.objects.get_or_create(
                conference=event, user=user,
                defaults={
                    "affiliation": "Fictional African Research Network",
                    "biography": "A fictional speaker and researcher exploring inclusive innovation and community knowledge.",
                    "expertise": "responsible technology, climate sustainability, innovation, knowledge",
                    "interests": "education, public health, innovation",
                    "speaker_confirmed": user.pk in speaker_ids,
                    "publish_profile": user.pk in speaker_ids,
                },
            )
        PromoCode.objects.get_or_create(
            conference=event, code="DEMO20",
            defaults={"kind": "percent", "value": Decimal("20"), "expires_at": timezone.now() + timedelta(days=30), "usage_limit": 50},
        )
        for notification in Notification.objects.filter(conference=event):
            if not Delivery.objects.filter(notification=notification).exists():
                Delivery.objects.create(
                    conference=event, notification=notification, recipient=notification.recipient,
                    subject=notification.subject, body=notification.body,
                )
        if event.programme_published and not event.programmepublication_set.exists():
            services.publish_programme(event, actor)
        Conference.objects.get_or_create(
            organisation=org, name="Workflow Sandbox Conference",
            defaults={
                "tagline": "Explore configurable forms and multi-round scoring.",
                "description": "An isolated fictional event for demonstrating workflow setup before assignments lock review configuration.",
                "venue": "Nairobi Demo Innovation Hub", "starts_at": event.starts_at, "ends_at": event.ends_at,
                "submission_deadline": timezone.now() + timedelta(days=30),
                "status": "open", "is_demo": True, "capacity": 100,
                "registration_fee": Decimal("1000"), "submission_fee": Decimal("250"),
                "review_rounds": 3,
                "custom_fields": [
                    {"key": "ethics", "label": "Ethics approval recorded?", "type": "boolean", "required": True},
                    {"key": "funding", "label": "Funding source", "type": "choice", "choices": ["Self-funded", "Institution", "Grant"]},
                    {"key": "grant", "label": "Grant reference", "type": "text", "required": True, "when": {"field": "funding", "equals": "Grant"}},
                ],
                "review_rubric": [
                    {"key": "relevance", "label": "Relevance", "weight": 40},
                    {"key": "rigour", "label": "Methodological rigour", "weight": 40},
                    {"key": "originality", "label": "Originality", "weight": 20},
                ],
            },
        )
        author = User.objects.filter(username="demo.author", memberships__organisation=org).first()
        if author and not Attachment.objects.filter(conference=event, owner=author, title="Demo presentation").exists():
            demo_services.store_upload(event, author, {
                "title": "Demo presentation", "purpose": "presentation", "submission": None,
                "file": SimpleUploadedFile("demo-presentation.pdf", exports.pdf("Fictional demo presentation", ["Research, knowledge and inclusive innovation.", "This file contains no real research or personal information."])),
            })
        self.stdout.write(self.style.SUCCESS("Extended demo fixtures ready. Existing accounts, passwords, registrations and reviews were preserved."))
        self.stdout.write("Includes editable workflow sandbox, partner profiles/packages, DEMO20 discount, private sample PDF, speaker profiles and local outbox.")
