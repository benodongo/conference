import os
import secrets
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Membership, Organisation, User
from events.models import (
    AuditEvent, Booth, Conference, Decision, Invoice, Notification, Registration,
    ReviewAssignment, Session, Sponsor, Submission, SubmissionVersion,
)


class Command(BaseCommand):
    help = "Create an isolated fictional conference with demo accounts and realistic data."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo seeding is available only with DJANGO_DEBUG=true.")
        if Organisation.objects.filter(slug="dsa-demo").exists():
            self.stdout.write("Demo workspace already exists; no accounts or records were changed.")
            return
        names = {
            "admin": ("Amara", "Okafor"), "manager": ("Daniel", "Otieno"),
            "chair": ("Nia", "Mensah"), "reviewer": ("Amina", "Kamau"),
            "author": ("Kwame", "Asante"), "attendee": ("Zuri", "Ndlovu"),
            "exhibitor": ("Lena", "Abebe"), "finance": ("Tari", "Banda"),
            "programme": ("Maya", "Adebayo"), "staff": ("Eli", "Mwangi"),
        }
        usernames = [f"demo.{role}" for role in names]
        if User.objects.filter(username__in=usernames).exists():
            raise CommandError("A demo username already exists outside this workspace. No data was changed.")
        password = os.environ.get("DSA_DEMO_PASSWORD") or secrets.token_urlsafe(15)
        if len(password) < 12:
            raise CommandError("DSA_DEMO_PASSWORD must contain at least 12 characters.")
        encoded = make_password(password)
        org = Organisation.objects.create(name="Digital Storytelling Africa", slug="dsa-demo")
        people = {}
        for role, (first, last) in names.items():
            user = User.objects.create(
                username=f"demo.{role}", first_name=first, last_name=last,
                email=f"{role}@dsa-demo.example.invalid", password=encoded,
            )
            Membership.objects.create(user=user, organisation=org, role=role)
            people[role] = user
        now = timezone.now()
        start = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=65), time(8)))
        event = Conference.objects.create(
            organisation=org, name="Africa Innovation and Knowledge Conference",
            tagline="Connecting minds. Advancing innovation. Shaping Africa's future.",
            description=(
                "A fictional two-day gathering of researchers, innovators and changemakers exploring "
                "how knowledge and collaboration can unlock Africa's next chapter.\n\n"
                "Join conversations on responsible technology, climate resilience, public health, "
                "creative economies and inclusive education. Present original research, discover "
                "emerging ideas and build connections across disciplines and borders."
            ),
            venue="Kenyatta International Convention Centre, Nairobi",
            starts_at=start, ends_at=start + timedelta(days=1, hours=10),
            submission_deadline=now + timedelta(days=30), capacity=600,
            registration_fee=Decimal("12500.00"), currency="KES",
            status="open", programme_published=True, is_demo=True,
        )
        reviewers = [people["reviewer"]]
        for index in range(19):
            user = User.objects.create(
                username=f"sample.reviewer.{index + 2:02d}", first_name=f"Reviewer {index + 2}",
                last_name="Demo", email=f"reviewer{index + 2}@example.invalid", password="!",
            )
            Membership.objects.create(user=user, organisation=org, role="reviewer")
            reviewers.append(user)
        first_names = ["Ayo", "Wanjiku", "Thandi", "Kofi", "Fatima", "Sipho", "Imani", "Omar", "Ada", "Tesfaye"]
        last_names = ["Okeke", "Mwangi", "Dlamini", "Boateng", "Diallo", "Moyo", "Hassan", "Banda", "Abebe", "Njeri"]
        countries = ["Kenya", "Ghana", "South Africa", "Nigeria", "Rwanda", "Ethiopia", "Senegal", "Uganda"]
        institutions = ["East Africa Research Institute", "Accra Innovation Lab", "Ubuntu Knowledge Network", "Nairobi Institute of Technology"]
        attendees = [people["author"], people["attendee"], people["exhibitor"]]
        for index in range(497):
            user = User.objects.create(
                username=f"sample.delegate.{index + 1:03d}",
                first_name=first_names[index % len(first_names)],
                last_name=last_names[(index // 10) % len(last_names)],
                email=f"delegate{index + 1:03d}@example.invalid", password="!",
            )
            Membership.objects.create(user=user, organisation=org, role="author" if index < 149 else "attendee")
            attendees.append(user)
        for index, user in enumerate(attendees):
            created = now - timedelta(days=48 - index % 49)
            paid = index % 7 != 0
            invoice = Invoice.objects.create(
                conference=event, owner=user, description="Conference registration",
                amount=event.registration_fee, status="paid" if paid else "pending",
                subtotal=event.registration_fee, paid_amount=event.registration_fee if paid else Decimal("0"),
                paid_at=created if paid else None,
                transaction_reference=f"DEMO-REG-{index + 1:04d}" if paid else "", created_at=created,
            )
            Registration.objects.create(
                conference=event, attendee=user, institution=institutions[index % 4],
                invoice=invoice, consent=True, share_with_exhibitors=False,
                checked_in_at=now - timedelta(hours=2) if paid and index < 38 else None, created_at=created,
            )
        event.registration_count = len(attendees)
        event.save(update_fields=["registration_count"])
        tracks = ["Responsible technology", "Climate & sustainability", "Public health", "Education & knowledge", "Creative economies"]
        titles = [
            "Community-led innovation for resilient African cities",
            "Responsible AI in public-service delivery",
            "Reimagining knowledge exchange through digital storytelling",
            "Climate-smart agriculture and local knowledge systems",
            "Building inclusive research networks across borders",
            "Digital health pathways for underserved communities",
            "Open science and the future of African scholarship",
            "Youth enterprise in the creative economy",
            "Strengthening access to multilingual education",
            "Turning research partnerships into lasting impact",
        ]
        abstract = (
            "This study examines how locally led partnerships can strengthen inclusive innovation across African communities. "
            "We investigate the relationship between access to knowledge, community participation and sustainable outcomes. "
            "Using a mixed-methods approach, the research combines interviews, participatory workshops and comparative case analysis "
            "across three illustrative settings. Findings highlight the importance of accessible infrastructure, trusted institutions "
            "and reciprocal knowledge exchange. The paper proposes a practical framework for collaboration among researchers, "
            "practitioners and community leaders. It concludes with recommendations for transparent governance, equitable funding "
            "and context-sensitive evaluation. All information in this submission is fictional demonstration content."
        )
        authors = [people["author"]] + attendees[3:152]
        for index, author in enumerate(authors):
            status = (
                "accepted" if index < 48 else "review" if index < 105 else
                "submitted" if index < 132 else "revision" if index < 140 else "draft"
            )
            submission = Submission.objects.create(
                conference=event, author=author,
                title=titles[index] if index < 10 else f"{titles[index % 10]}: perspective {index // 10 + 1}",
                abstract=abstract, affiliation=institutions[index % 4], country=countries[index % 8],
                category=["paper", "paper", "paper", "poster", "panel"][index % 5],
                track=tracks[index % 5], keywords="innovation, community, knowledge exchange",
                consent=True, status=status, created_at=now - timedelta(days=index % 24),
            )
            if status != "draft":
                SubmissionVersion.objects.create(
                    submission=submission, number=1,
                    snapshot={name: getattr(submission, name) for name in (
                        "title", "abstract", "coauthors", "affiliation", "country", "category", "track", "keywords"
                    )},
                )
            if status in {"accepted", "review", "revision"}:
                for round_number in (1, 2):
                    if status == "review" and index % 2 and round_number == 2:
                        continue
                    complete = status != "review" or round_number == 1 or index % 4 == 0
                    ReviewAssignment.objects.create(
                        submission=submission, reviewer=reviewers[index % 20],
                        round_number=round_number, version=1, deadline=now + timedelta(days=12),
                        score=4 + index % 2 if complete else None,
                        comments="Clear relevance to the conference themes and a well-defined contribution." if complete else "",
                        completed_at=now - timedelta(days=2) if complete else None,
                    )
            if status in {"accepted", "revision"}:
                Decision.objects.create(
                    submission=submission, actor=people["chair"], outcome=status,
                    rationale="Accepted following two completed review rounds." if status == "accepted" else "Please clarify the methodology and resubmit.",
                )
            if index < 8:
                session_start = start + timedelta(days=index // 4, hours=1 + (index % 4) * 2)
                Session.objects.create(
                    conference=event, submission=submission, title=submission.title, description=abstract,
                    track=submission.track, speaker=author, speaker_names=author.get_full_name(),
                    room=["Innovation Hall", "Knowledge Room"][index % 2],
                    starts_at=session_start, ends_at=session_start + timedelta(minutes=45),
                )
        for index in range(25):
            status = "sold" if index < 14 else "reserved" if index < 20 else "available"
            booth = Booth.objects.create(
                conference=event, number=f"B{index + 1:02d}",
                category="Premium" if index < 5 else "Standard",
                size="6m x 3m" if index < 5 else "3m x 3m",
                price=Decimal("85000") if index < 5 else Decimal("45000"), status=status,
            )
            if status != "available":
                owner = people["exhibitor"] if index == 0 else attendees[index + 10]
                invoice = Invoice.objects.create(
                    conference=event, owner=owner, description=f"Exhibition booth {booth.number}",
                    amount=booth.price, status="paid" if status == "sold" else "pending",
                    subtotal=booth.price, paid_amount=booth.price if status == "sold" else Decimal("0"),
                    paid_at=now if status == "sold" else None,
                    transaction_reference=f"DEMO-BOOTH-{booth.number}" if status == "sold" else "",
                )
                booth.reserved_by = owner
                booth.reserved_until = now + timedelta(minutes=30)
                booth.invoice = invoice
                booth.save()
        for index, (name, package, amount) in enumerate([
            ("Ubuntu Innovation Group", "Platinum", "2500000"),
            ("Savanna Digital", "Gold", "1500000"),
            ("Baobab Research Network", "Gold", "1500000"),
            ("Kijani Futures", "Silver", "750000"),
            ("Imara Knowledge Partners", "Bronze", "350000"),
        ]):
            Sponsor.objects.create(
                conference=event, name=name, package=package, amount=Decimal(amount),
                contact=f"partner{index + 1}@example.invalid",
                deliverables="Brand artwork and logo\nExhibition presence\nProgramme acknowledgement",
                fulfilled=index < 2,
            )
        for role, user in people.items():
            Notification.objects.create(
                conference=event, recipient=user, subject="Welcome to your conference workspace",
                body=f"You are signed in as {role}. This workspace contains fictional demonstration data only.",
            )
        AuditEvent.objects.create(conference=event, actor=people["admin"], action="demo.created", detail="Fictional conference dataset initialized")
        self.stdout.write(self.style.SUCCESS(f"Created fictional conference #{event.pk}: 500 attendees, 150 abstracts, 20 reviewers, 25 booths and 5 sponsors."))
        self.stdout.write("Demo usernames: " + ", ".join(usernames))
        self.stdout.write(f"Demo password (all demo.* accounts): {password}")
        self.stdout.write("Sample accounts cannot log in. Demo administrators are not Django superusers.")
