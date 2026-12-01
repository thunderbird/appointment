import logging

import sentry_sdk

from appointment.celery_app import celery
from appointment.tasks.locks import TaskLockFailed, task_lock


@celery.task
def expire_holds():
    from appointment.commands.expire_holds import run

    try:
        with task_lock(expire_holds.__name__):
            logging.info('Starting expired booking hold check')
            run()
            logging.info('Expired booking hold check complete')
    except TaskLockFailed:
        logging.info('Expired booking hold check is already running, skipping.')
    except Exception as e:
        logging.error(f'Expired booking hold check failed: {e}')
        sentry_sdk.capture_exception(e)
        raise
