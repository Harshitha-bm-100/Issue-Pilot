# Import the app so @shared_task uses it when Django starts.
from .celery import app as celery_app

__all__ = ("celery_app",)
