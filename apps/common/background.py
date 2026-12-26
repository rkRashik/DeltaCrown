"""Run a Celery task on a site that has no worker."""
import logging
import threading

from django.conf import settings
from django.db import close_old_connections, transaction

logger = logging.getLogger(__name__)


def run_task(task, *args, **kwargs):
    """Queue the task when there is a broker. Without one (free hosting) a queued task would never run, so do it in a
    thread once the data is saved. shortcut: the task is lost if the site restarts meanwhile, use a worker when paid."""
    if settings.CELERY_TASK_ALWAYS_EAGER or not str(settings.CELERY_BROKER_URL).startswith('memory'):
        task.delay(*args, **kwargs)
        return

    def work():
        close_old_connections()
        try:
            task.apply(args=args, kwargs=kwargs)
        except Exception:
            logger.exception('Background task failed: %s', task.name)
        finally:
            close_old_connections()

    transaction.on_commit(threading.Thread(target=work, name=f'task-{task.name}', daemon=True).start)
