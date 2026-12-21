from django.contrib import admin
from django.urls import include, path
from fuelroute.views import home

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("fuelroute.urls")),
    path("", home, name="home"),
]
