"""Revert expired booking modifications.

Run periodically to revert slots whose proposed modification was not decided
on by the booker before the booking token expired. The remote calendar event
is never moved for an undecided modification, so reverting the slot's start
time and status in the database fully restores the original booking.
"""

import logging
from datetime import datetime

from ..database import repo
from ..dependencies.database import get_engine_and_session
from ..main import _common_setup


def run():
    _common_setup()

    _, SessionLocal = get_engine_and_session()
    db = SessionLocal()

    reverted = 0
    try:
        expired_slots = repo.slot.get_expired_modifications(db, datetime.now())
        for slot in expired_slots:
            if repo.slot.revert_modification(db, slot.id):
                reverted += 1

        if reverted:
            logging.info(f'Reverted {reverted} expired booking modification(s).')
    finally:
        db.close()

    return reverted
