from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.db.models import Q
from django.utils import timezone

from accounts.models import Membership, User
from .access import event_memberships
from .configuration import custom_field, validate_answers
from .models import Conference, Registration, ReviewAssignment, Session, Sponsor, Submission


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class ConferenceForm(forms.ModelForm):
    class Meta:
        model = Conference
        fields = [
            "name", "tagline", "description", "venue", "starts_at", "ends_at",
            "submission_deadline", "capacity", "registration_fee", "currency", "word_limit", "status",
        ]
        widgets = {
            "starts_at": DateTimeInput(), "ends_at": DateTimeInput(),
            "submission_deadline": DateTimeInput(), "description": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_currency(self):
        value = self.cleaned_data["currency"].upper()
        if len(value) != 3 or not value.isascii() or not value.isalpha():
            raise forms.ValidationError("Use a three-letter currency code, for example KES.")
        return value


class SignupForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "first_name", "last_name", "email"]


class SubmissionForm(forms.ModelForm):
    def __init__(self, *args, conference=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.conference = conference
        if conference:
            for spec in conference.custom_fields:
                field = custom_field(spec, required=False)
                field.initial = self.instance.extra_answers.get(spec["key"])
                if spec.get("when"):
                    field.help_text = f'Applies when {spec["when"]["field"]} equals {spec["when"]["equals"]}.'
                self.fields[f"custom_{spec['key']}"] = field

    def clean(self):
        data = super().clean()
        if self.conference:
            answers = {spec["key"]: data.get(f"custom_{spec['key']}") for spec in self.conference.custom_fields}
            data["extra_answers"] = validate_answers(
                self.conference.custom_fields, answers, partial=self.data.get("intent") != "submit"
            )
        return data

    class Meta:
        model = Submission
        fields = [
            "title", "category", "track", "abstract", "keywords", "affiliation", "country", "coauthors", "consent",
        ]
        labels = {"consent": "I have permission from all authors and consent to conference processing."}
        widgets = {"abstract": forms.Textarea(attrs={"rows": 9}), "coauthors": forms.Textarea(attrs={"rows": 3})}


class AssignmentForm(forms.Form):
    reviewer = forms.ModelChoiceField(queryset=User.objects.none())
    round_number = forms.TypedChoiceField(coerce=int)
    deadline = forms.DateTimeField(widget=DateTimeInput())

    def __init__(self, *args, conference, **kwargs):
        super().__init__(*args, **kwargs)
        active = event_memberships(conference).filter(role=Membership.Role.REVIEWER)
        self.fields["reviewer"].queryset = User.objects.filter(pk__in=active.values("user_id"))
        self.fields["round_number"].choices = [(n, f"Round {n}") for n in range(1, conference.review_rounds + 1)]


class ReviewForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.rubric:
            self.fields.pop("score")
            for item in self.instance.rubric:
                self.fields[f"criterion_{item['key']}"] = forms.IntegerField(
                    label=f"{item['label']} (1-5, weight {item['weight']})",
                    min_value=1, max_value=5, required=False,
                    initial=self.instance.criterion_scores.get(item["key"]),
                )

    def clean(self):
        data = super().clean()
        data["criterion_scores"] = {
            item["key"]: data.get(f"criterion_{item['key']}") for item in self.instance.rubric
        }
        return data

    class Meta:
        model = ReviewAssignment
        fields = ["score", "comments", "conflict"]
        labels = {"score": "Overall score (1-5)", "conflict": "I declare a conflict of interest"}
        help_texts = {"comments": "Assess relevance, originality and methodological clarity. Do not include author identities."}
        widgets = {"comments": forms.Textarea(attrs={"rows": 7})}


class DecisionForm(forms.Form):
    outcome = forms.ChoiceField(choices=[
        (Submission.Status.ACCEPTED, "Accept"), (Submission.Status.REVISION, "Request revisions"),
        (Submission.Status.REJECTED, "Reject"), (Submission.Status.WAITLISTED, "Waitlist"),
        (Submission.Status.DEFERRED, "Defer"), (Submission.Status.ADDITIONAL, "Request additional review"),
    ])
    rationale = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}))


class RegistrationForm(forms.ModelForm):
    consent = forms.BooleanField(label="I agree to processing my details for this conference.")
    promo_code = forms.CharField(max_length=30, required=False, label="Promotional code")

    class Meta:
        model = Registration
        fields = [
            "institution", "dietary_requirements", "accessibility_requirements", "consent", "share_with_exhibitors",
        ]
        labels = {"share_with_exhibitors": "I opt in to sharing my details with exhibitors."}


class ScheduleForm(forms.ModelForm):
    room = forms.CharField(max_length=100)
    starts_at = forms.DateTimeField(widget=DateTimeInput())
    ends_at = forms.DateTimeField(widget=DateTimeInput())
    capacity = forms.IntegerField(min_value=1, required=False)

    def clean_capacity(self):
        return self.cleaned_data.get("capacity") or self.instance.capacity or 100

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.conference_id:
            self.fields["additional_speakers"].queryset = User.objects.filter(
                pk__in=event_memberships(self.instance.conference).values("user_id")
            )

    class Meta:
        model = Session
        fields = ["room", "starts_at", "ends_at", "capacity", "additional_speakers"]


class SponsorForm(forms.ModelForm):
    class Meta:
        model = Sponsor
        fields = ["name", "package", "amount", "contact", "deliverables", "fulfilled"]
        widgets = {"deliverables": forms.Textarea(attrs={"rows": 4})}


class CheckInForm(forms.Form):
    token = forms.CharField(label="Signed badge token", widget=forms.Textarea(attrs={"rows": 3}))
