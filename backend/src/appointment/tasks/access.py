import logging
import sentry_sdk

from appointment.celery_app import celery
from appointment.tasks.locks import TaskLockFailed, task_lock


@celery.task
def sweep_lost_access():
    from appointment.commands.sweep_lost_access import run

    try:
        with task_lock(sweep_lost_access.__name__):
            logging.info('Starting lost access sweep')
            run()
            logging.info('Lost access sweep complete')
    except TaskLockFailed:
        logging.info('Lost access sweep is already running, skipping.')
    except Exception as e:
        logging.error(f'Lost access sweep failed: {e}')
        sentry_sdk.capture_exception(e)
        raise
