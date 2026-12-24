import logging
import re
import secrets
import shutil
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db import connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.utils import ConnectionHandler
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import Membership, Organisation, User
from .models import Conference, PromoCode, ReviewAssignment, Session


def directory(key):
    if not re.fullmatch(r"\d+-[0-9a-f]{32}", key):
        raise ValueError("Invalid demo identifier")
    return Path(settings.MEDIA_ROOT) / "guest-demos" / key


def discard(key):
    folder = directory(key)
    if folder.is_dir():
        try:
            shutil.rmtree(folder)
        except OSError:
            logging.getLogger(__name__).warning("Demo cleanup deferred until next sweep", exc_info=True)


def sweep():
    root = Path(settings.MEDIA_ROOT) / "guest-demos"
    now = timezone.now().timestamp()
    if root.is_dir():
        for child in root.iterdir():
            if re.fullmatch(r"\d+-[0-9a-f]{32}", child.name) and int(child.name.split("-")[0]) <= now:
                discard(child.name)


@contextmanager
def guest_database(key):
    # Bind only this execution context. Existing atomic blocks and ORM queries
    # must share the same guest connection; session middleware runs outside it.
    original = connections["default"]
    db = ConnectionHandler({"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": directory(key) / "workspace.sqlite3",
        "OPTIONS": {"timeout": 20},
        "GUEST_KEY": key,
    }})["default"]
    connections["default"] = db
    try:
        yield db
    finally:
        connections["default"] = original
        db.close()


def provision(key):
    folder = directory(key)
    folder.mkdir(parents=True, mode=0o700)
    shutil.copyfile(settings.BASE_DIR / "demo.sqlite3", folder / "workspace.sqlite3")
    with guest_database(key) as db:
        executor = MigrationExecutor(db)
        executor.migrate(executor.loader.graph.leaf_nodes())
        with transaction.atomic():
            Organisation.objects.update(plan=Organisation.Plan.PRO)
            now = timezone.now()
            first = Conference.objects.order_by("pk").first()
            shift = timedelta(days=(now.date() - first.starts_at.date()).days + 40)
            for model in (Conference, Session):
                for item in model.objects.filter(starts_at__isnull=False):
                    item.starts_at += shift
                    if item.ends_at:
                        item.ends_at += shift
                    if model == Conference:
                        item.submission_deadline = now + timedelta(days=14)
                    item.save()
            ReviewAssignment.objects.filter(completed_at=None).update(deadline=now + timedelta(days=21))
            PromoCode.objects.update(expires_at=now + timedelta(days=30))


def current(request):
    guest = request.session.get("guest_demo")
    if guest and (timezone.now().timestamp() >= guest["expires"]
                  or not (directory(guest["key"]) / "workspace.sqlite3").is_file()):
        del request.session["guest_demo"]
        discard(guest["key"])
        messages.info(request, "Your demo has ended. Sign in for a fresh copy.")
        return None
    return guest


@never_cache
@require_http_methods(["GET", "POST"])
def demo(request):
    if current(request):
        return redirect("/demo/app/")
    now = timezone.now().timestamp()
    challenge = request.session.get("demo_challenge")
    if not challenge or now >= challenge["expires"]:
        challenge = {"code": str(secrets.randbelow(900000) + 100000), "expires": now + 300}
        request.session["demo_challenge"] = challenge
        if request.method == "POST":
            messages.error(request, "That sign-in has expired. Use the new code below.")
    elif request.method == "POST":
        if request.POST.get("code", "").strip() == challenge["code"]:
            sweep()
            expires = now + 1800
            key = f"{int(expires) + 1}-{secrets.token_hex(16)}"
            try:
                provision(key)
            except Exception:
                discard(key)
                raise
            del request.session["demo_challenge"]
            request.session["guest_demo"] = {"expires": expires, "key": key, "role": "admin"}
            return redirect("/demo/app/")
        messages.error(request, "Enter the six-digit code shown on this page.")
    return render(request, "events/demo_login.html", {"code": challenge["code"]})


@require_POST
def end(request):
    guest = request.session.pop("guest_demo", None)
    if guest:
        discard(guest["key"])
    return redirect("demo")


@require_POST
def switch(request):
    guest = current(request)
    if not guest:
        return redirect("demo")
    role = request.POST.get("role")
    if role not in Membership.Role.values:
        return HttpResponseBadRequest("Choose a demo role.")
    request.session["guest_demo"] = {**guest, "role": role}
    event = request.POST.get("event", "")
    if event in {"1", "2"}:
        return redirect(f"/demo/app/events/{event}/")
    return redirect("/demo/app/")


class GuestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/demo/app/"):
            return self.get_response(request)
        guest = current(request)
        if not guest:
            return redirect("demo")
        request.urlconf = "events.guest_urls"
        request.demo_roles = Membership.Role.choices
        request.demo_role = guest["role"]
        request.demo_seconds = int(guest["expires"] - timezone.now().timestamp()) + 1
        with guest_database(guest["key"]):
            request.user = User.objects.get(username="demo." + guest["role"], is_active=True)
            response = self.get_response(request)
        add_never_cache_headers(response)
        return response
