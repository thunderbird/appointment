import logging

import sentry_sdk

from appointment.celery_app import celery
from appointment.tasks.locks import TaskLockFailed, task_lock


@celery.task
def revert_expired_modifications():
    from appointment.commands.revert_expired_modifications import run

    try:
        with task_lock(revert_expired_modifications.__name__):
            logging.info('Starting expired booking modification check')
            run()
            logging.info('Expired booking modification check complete')
    except TaskLockFailed:
        logging.info('Expired booking modification check is already running, skipping.')
    except Exception as e:
        logging.error(f'Expired booking modification check failed: {e}')
        sentry_sdk.capture_exception(e)
        raise
