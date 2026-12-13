from django.urls import path

from apps.common.views import health, run_cron_job

urlpatterns = [
    path("health/", health, name="health"),
    path("cron/<slug:job>/", run_cron_job, name="cron-job"),
]
