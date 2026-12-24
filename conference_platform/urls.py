from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from events import guest

urlpatterns = [
    path("demo/", guest.demo, name="demo"),
    path("demo/end/", guest.end, name="demo_end"),
    path("demo/role/", guest.switch, name="demo_role"),
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("events.urls")),
]
