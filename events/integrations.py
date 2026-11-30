from django.core.exceptions import ValidationError

INTEGRATIONS = [
    {"name": "Hosted payments", "mode": "Local sandbox", "provider": "Payment gateway", "purpose": "Checkout, signed webhooks and settlement reconciliation"},
    {"name": "Email", "mode": "Local outbox preview", "provider": "Approved SMTP service", "purpose": "Delivery, retries and bounce monitoring"},
    {"name": "SMS", "mode": "Local outbox preview", "provider": "Approved SMS gateway", "purpose": "Transactional reminders and event updates"},
    {"name": "Generative AI", "mode": "Disabled stub", "provider": "Approved AI provider", "purpose": "Model summaries, rubric assistance and natural-language queries"},
    {"name": "Identity / MFA", "mode": "Disabled stub", "provider": "Approved identity provider / MFA library", "purpose": "SSO and privileged-account multifactor authentication"},
    {"name": "Malware scanning", "mode": "Quarantine boundary", "provider": "Approved malware scanner", "purpose": "Production release of uploaded files"},
    {"name": "Cloud storage", "mode": "Private local files", "provider": "Approved object storage", "purpose": "Encrypted documents, backups and signed downloads"},
    {"name": "CRM / LMS / accounting", "mode": "CSV / documented stub", "provider": "Approved enterprise APIs", "purpose": "Tenant-authorized synchronization"},
]


def hosted_checkout(invoice):
    raise ValidationError("Live checkout is not configured. Select and approve a provider before enabling network calls.")


def generate_ai_summary(submission):
    raise ValidationError("Generative AI is not configured. No submission content has been sent to an external service.")
