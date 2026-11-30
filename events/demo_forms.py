import re
import uuid
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from accounts.models import Membership, User
from .access import event_memberships
from .forms import ConferenceForm, DateTimeInput, SignupForm
from .models import (
    Attachment, Booth, Conference, Exhibitor, Lead, ParticipantProfile,
    PromoCode, SponsorshipPackage, Submission,
)


class WorkflowSettingsForm(forms.ModelForm):
    class Meta:
        model = Conference
        fields = [
            "accent_color", "welcome_message", "custom_fields", "review_rounds",
            "review_model", "review_rubric", "submission_fee", "tax_percent",
        ]
        widgets = {
            "custom_fields": forms.Textarea(attrs={"rows": 9}),
            "review_rubric": forms.Textarea(attrs={"rows": 7}),
        }
        help_texts = {
            "custom_fields": 'Example: [{"key":"funding","label":"Funding source","type":"text","required":true}]. Types: text, long_text, number, date, choice, boolean. choice needs a choices list. Optional when: {"field":"earlier_key","equals":"value"}.',
            "review_rubric": 'Example: [{"key":"relevance","label":"Relevance","weight":60},{"key":"rigour","label":"Methodological rigour","weight":40}]. Each criterion is scored 1-5. Empty list uses one overall score.',
            "review_model": "Settings lock once reviews are assigned, protecting existing review contracts.",
        }

    def clean_accent_color(self):
        value = self.cleaned_data["accent_color"]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValidationError("Use a six-digit hexadecimal colour, for example #6356db.")
        return value


class WorkspaceForm(ConferenceForm):
    organisation_name = forms.CharField(max_length=180, label="Organisation name")


class MemberCreateForm(SignupForm):
    role = forms.ChoiceField(choices=Membership.Role.choices)


class MembershipForm(forms.ModelForm):
    class Meta:
        model = Membership
        fields = ["role", "expires_at", "restrict_to_events", "conferences"]
        widgets = {"expires_at": DateTimeInput(), "conferences": forms.CheckboxSelectMultiple()}
        help_texts = {"restrict_to_events": "When enabled, only the selected conferences are accessible. No selection means no event access."}

    def __init__(self, *args, organisation, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["conferences"].queryset = Conference.objects.filter(organisation=organisation)


class ProfileForm(forms.ModelForm):
    class Meta:
        model = ParticipantProfile
        fields = ["affiliation", "biography", "expertise", "interests", "speaker_confirmed", "publish_profile"]
        widgets = {"biography": forms.Textarea(attrs={"rows": 5})}
        help_texts = {"expertise": "Comma-separated topics used by local reviewer matching.", "publish_profile": "Allow your biography and affiliation on the published speaker directory."}


class UploadForm(forms.ModelForm):
    class Meta:
        model = Attachment
        fields = ["title", "purpose", "submission", "file"]
        help_texts = {"file": "PDF, UTF-8 text or PNG, up to 10 MB. Demo files are private but not malware-scanned."}

    def __init__(self, *args, conference, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["submission"].queryset = Submission.objects.filter(conference=conference, author=user)
        self.fields["submission"].label_from_instance = lambda item: f"#{item.pk} {item.title}"

    def clean_file(self):
        from .demo_services import inspect_upload
        value = self.cleaned_data["file"]
        inspect_upload(value)
        return value


class ExhibitorForm(forms.ModelForm):
    class Meta:
        model = Exhibitor
        fields = ["name", "description", "website", "contact_email", "representatives"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5}), "representatives": forms.CheckboxSelectMultiple()}

    def __init__(self, *args, conference, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["representatives"].queryset = User.objects.filter(
            pk__in=event_memberships(conference).values("user_id")
        )

    def clean_website(self):
        value = self.cleaned_data["website"]
        if value and not value.lower().startswith(("https://", "http://")):
            raise ValidationError("Use an http or https website.")
        return value


class LeadForm(forms.Form):
    badge = forms.CharField(label="Attendee badge token / QR payload", widget=forms.Textarea(attrs={"rows": 3}))
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}), max_length=4000)
    follow_up = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))


class PackageForm(forms.ModelForm):
    class Meta:
        model = SponsorshipPackage
        fields = ["name", "price", "benefits", "slots"]
        widgets = {"benefits": forms.Textarea(attrs={"rows": 4})}


class SponsorBookingForm(forms.Form):
    company_name = forms.CharField(max_length=160)
    contact_email = forms.EmailField()
    company_profile = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}))


class SponsorPortalForm(forms.Form):
    company_profile = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}))


class BoothForm(forms.ModelForm):
    class Meta:
        model = Booth
        fields = ["number", "category", "size", "price", "x", "y"]
        help_texts = {"x": "Horizontal position on the 1000 x 1000 hall canvas (0-900).", "y": "Vertical position (0-900)."}


class PromoForm(forms.ModelForm):
    class Meta:
        model = PromoCode
        fields = ["code", "kind", "value", "expires_at", "usage_limit"]
        widgets = {"expires_at": DateTimeInput()}

    def clean_code(self):
        return self.cleaned_data["code"].upper().strip()

    def clean(self):
        data = super().clean()
        if data.get("kind") == "percent" and data.get("value", 0) > 100:
            raise ValidationError("A percentage discount cannot exceed 100.")
        return data


class TransactionForm(forms.Form):
    amount = forms.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0.01"))
    idempotency_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    note = forms.CharField(max_length=240, required=False)


class BroadcastForm(forms.Form):
    audience = forms.ChoiceField(choices=[("all", "All active event members"), *Membership.Role.choices])
    channel = forms.ChoiceField(choices=[("email", "Email preview"), ("sms", "SMS preview")])
    subject = forms.CharField(max_length=180)
    body = forms.CharField(widget=forms.Textarea(attrs={"rows": 7}), max_length=10000, help_text="Personalization: {{ first_name }}, {{ conference }}. Delivery is simulated locally.")


class AssistantForm(forms.Form):
    question = forms.CharField(max_length=300, widget=forms.TextInput(attrs={"placeholder": "How many abstracts are awaiting review?"}))
