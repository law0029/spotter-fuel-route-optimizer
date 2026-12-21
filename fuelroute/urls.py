from django.urls import path
from .views import health, optimize_route, station_stats

urlpatterns = [
    path("health/", health, name="health"),
    path("stations/stats/", station_stats, name="station-stats"),
    path("routes/optimize/", optimize_route, name="optimize-route"),
]
