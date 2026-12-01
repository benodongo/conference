import os
import runpy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase


@patch.dict(os.environ, {}, clear=True)
class BootstrapAdminTests(TestCase):
    def configure(self, **overrides):
        os.environ.update({
            "DJANGO_SUPERUSER_USERNAME": "platform-admin",
            "DJANGO_SUPERUSER_EMAIL": "admin@example.invalid",
            "DJANGO_SUPERUSER_PASSWORD": "A-unique-bootstrap-secret-8347!",
            **overrides,
        })

    def bootstrap(self):
        call_command("bootstrap_admin", stdout=StringIO())

    def test_creates_admin_and_never_resets_existing_password(self):
        self.configure()
        self.bootstrap()
        user = get_user_model().objects.get(username="platform-admin")
        self.assertTrue(user.is_active and user.is_staff and user.is_superuser)
        self.assertTrue(user.check_password(os.environ["DJANGO_SUPERUSER_PASSWORD"]))
        original_hash = user.password
        os.environ["DJANGO_SUPERUSER_PASSWORD"] = "A-different-bootstrap-secret-9931!"
        self.bootstrap()
        user.refresh_from_db()
        self.assertEqual(user.password, original_hash)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_absent_secrets_skip_but_partial_configuration_fails(self):
        self.bootstrap()
        self.assertFalse(get_user_model().objects.exists())
        os.environ["DJANGO_SUPERUSER_USERNAME"] = "platform-admin"
        with self.assertRaisesMessage(CommandError, "Set all three"):
            self.bootstrap()

    def test_rejects_weak_password_and_invalid_email_without_creating_user(self):
        for overrides in (
            {"DJANGO_SUPERUSER_PASSWORD": "password"},
            {"DJANGO_SUPERUSER_EMAIL": "invalid-email"},
        ):
            with self.subTest(overrides=list(overrides)):
                self.configure(**overrides)
                with self.assertRaises(CommandError):
                    self.bootstrap()
                self.assertFalse(get_user_model().objects.exists())

    def test_never_promotes_an_existing_account(self):
        self.configure()
        user = get_user_model().objects.create_user(username="platform-admin", password="old-secret")
        with self.assertRaisesMessage(CommandError, "not an active superuser"):
            self.bootstrap()
        user.refresh_from_db()
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password("old-secret"))


class DeploymentSettingsTests(SimpleTestCase):
    def load_settings(self, **environment):
        settings_path = Path(__file__).resolve().parent.parent / "conference_platform" / "settings.py"
        with patch.dict(os.environ, {"DJANGO_SECRET_KEY": "test-only-signing-key", **environment}, clear=True):
            return runpy.run_path(str(settings_path))

    def test_local_development_keeps_sqlite_and_does_not_trust_proxy(self):
        settings = self.load_settings()
        self.assertTrue(settings["DEBUG"])
        self.assertEqual(settings["DATABASES"]["default"]["ENGINE"], "django.db.backends.sqlite3")
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", settings)

    def test_render_uses_postgres_https_and_production_static_storage(self):
        settings = self.load_settings(
            RENDER="true",
            RENDER_EXTERNAL_HOSTNAME="conference-test.onrender.com",
            DATABASE_URL="postgresql://test:secret@localhost:5432/conference?sslmode=require",
            DJANGO_ALLOWED_HOSTS="conference.example.com",
            DJANGO_CSRF_TRUSTED_ORIGINS="https://conference.example.com",
        )
        self.assertFalse(settings["DEBUG"])
        database = settings["DATABASES"]["default"]
        self.assertEqual(database["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(database["NAME"], "conference")
        self.assertEqual(database["OPTIONS"]["sslmode"], "require")
        self.assertNotIn("timeout", database.get("OPTIONS", {}))
        self.assertIn("conference-test.onrender.com", settings["ALLOWED_HOSTS"])
        self.assertIn("https://conference-test.onrender.com", settings["CSRF_TRUSTED_ORIGINS"])
        self.assertIn("https://conference.example.com", settings["CSRF_TRUSTED_ORIGINS"])
        self.assertEqual(settings["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(
            settings["STORAGES"]["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )
        self.assertEqual(settings["MIDDLEWARE"][1], "whitenoise.middleware.WhiteNoiseMiddleware")

    def test_render_requires_database_and_rejects_non_postgres_urls(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DATABASE_URL is required"):
            self.load_settings(RENDER="true")
        with self.assertRaisesMessage(ImproperlyConfigured, "PostgreSQL"):
            self.load_settings(DATABASE_URL="sqlite:///temporary.sqlite3")

    def test_render_requires_environment_signing_secret(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_SECRET_KEY is required"):
            self.load_settings(RENDER="true", DJANGO_SECRET_KEY="")
