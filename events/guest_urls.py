from django.urls import include, path

from . import guest

# Only GuestMiddleware installs this URL configuration.
urlpatterns = [
    path("demo/", guest.demo, name="demo"),
    path("demo/end/", guest.end, name="logout"),
    path("demo/role/", guest.switch, name="demo_role"),
    path("demo/app/", include("events.urls")),
]
