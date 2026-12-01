import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction


class Command(BaseCommand):
    help = "Create an initial superuser from environment secrets without changing existing accounts."

    def handle(self, *args, **options):
        username = os.environ.get("DJANGO_SUPERUSER_USERNAME")
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL")
        password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")
        if not any((username, email, password)):
            self.stdout.write("Admin bootstrap skipped: no bootstrap environment variables set.")
            return
        if not all((username, email, password)):
            raise CommandError(
                "Set all three DJANGO_SUPERUSER_USERNAME, DJANGO_SUPERUSER_EMAIL and "
                "DJANGO_SUPERUSER_PASSWORD variables, or remove all three."
            )

        User = get_user_model()
        with transaction.atomic():
            existing = User.objects.filter(username=username).first()
            if existing:
                if not (existing.is_active and existing.is_staff and existing.is_superuser):
                    raise CommandError("Bootstrap username belongs to an account that is not an active superuser.")
                self.stdout.write("Bootstrap superuser already exists; no changes made.")
                return

            user = User(username=username, email=email, is_staff=True, is_superuser=True)
            try:
                user.full_clean(exclude=["password"])
                validate_email(email)
                validate_password(password, user=user)
            except ValidationError as exc:
                raise CommandError("; ".join(exc.messages)) from exc
            User.objects.create_superuser(username=username, email=email, password=password)
        self.stdout.write(self.style.SUCCESS("Bootstrap superuser created. Remove all three bootstrap environment variables."))
