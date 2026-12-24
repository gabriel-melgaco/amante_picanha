from pathlib import Path
import os
import sys

from celery import Celery
from celery.signals import beat_init
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('config')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()


@beat_init.connect
def _attach_beat_snapshot_observer(sender=None, **kwargs):
    from config.beat_snapshot import attach_beat_snapshot_observer

    attach_beat_snapshot_observer(sender)


def require_broker_url(broker_url=None, *, testing=None):
    url = settings.CELERY_BROKER_URL if broker_url is None else broker_url
    test_mode = settings.CELERY_TESTING if testing is None else testing
    if url:
        return url
    if test_mode:
        return 'memory://'
    raise ImproperlyConfigured(
        'CELERY_BROKER_URL is required outside explicit test mode.'
    )


def _is_worker_or_beat_argv(argv):
    if not argv or Path(argv[0]).name != 'celery':
        return False
    return bool({'worker', 'beat'}.intersection(argv[1:]))


if _is_worker_or_beat_argv(sys.argv):
    require_broker_url()
