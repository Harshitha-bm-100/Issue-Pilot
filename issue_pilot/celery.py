import os

from celery import Celery

# The worker process does not go through manage.py, so set this itself.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "issue_pilot.settings")

app = Celery("issue_pilot")
# Read CELERY_* values from settings.py.
app.config_from_object("django.conf:settings", namespace="CELERY")
# Find issues/tasks.py and any other tasks modules.
app.autodiscover_tasks()
