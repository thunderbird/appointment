"""Module: repo.slot

Repository providing CRUD functions for slot database models.
"""

from sqlalchemy.orm import Session
from .. import models, schemas


""" SLOT repository functions
"""


def get(db: Session, slot_id: int) -> models.Slot | None:
    """retrieve slot by id"""
    if slot_id:
        return db.get(models.Slot, slot_id)
    return None


def get_by_subscriber(db: Session, subscriber_id: int):
    """retrieve list of slots by subscriber id"""

    # We need to walk through Calendars to attach Appointments, and Appointments to get Slots
    return (
        db.query(models.Slot)
        .join(models.Appointment)
        .join(models.Calendar)
        .filter(models.Calendar.owner_id == subscriber_id)
        .filter(models.Appointment.calendar_id == models.Calendar.id)
        .filter(models.Slot.appointment_id == models.Appointment.id)
        .all()
    )


def add_for_appointment(db: Session, slots: list[schemas.SlotBase], appointment_id: int):
    """create new slots for appointment of given id"""
    return_slots = []
    for slot in slots:
        db_slot = models.Slot(**slot.model_dump())
        db_slot.appointment_id = appointment_id
        db.add(db_slot)
        return_slots.append(db_slot)
    db.commit()
    return return_slots


def add_for_schedule(db: Session, slot: schemas.SlotBase, schedule_id: int):
    """create new slot for schedule of given id"""
    db_slot = models.Slot(**slot.model_dump())
    db_slot.schedule_id = schedule_id
    db.add(db_slot)
    db.commit()
    db.refresh(db_slot)
    return db_slot


def exists_on_schedule(db: Session, slot: schemas.SlotBase, schedule_id: int, exclude_slot_id: int = None):
    """check if given slot is already requested or booked for schedule of given id"""
    query = (
        db.query(models.Slot)
        .filter(models.Slot.schedule_id == schedule_id)
        .filter(models.Slot.start == slot.start)
        .filter(models.Slot.duration == slot.duration)
        .filter(models.Slot.booking_status.in_([models.BookingStatus.requested, models.BookingStatus.booked]))
    )
    if exclude_slot_id is not None:
        query = query.filter(models.Slot.id != exclude_slot_id)
    db_slot = query.first()
    return db_slot is not None


def revert_modification(db: Session, slot_id: int) -> models.Slot | None:
    """Revert a slot whose modification is still undecided back to its original
    start time and booked status, clearing the modification state.

    The remote calendar event was never moved for an undecided modification,
    so restoring the database state fully reverts the modification.
    """
    db_slot = get(db, slot_id)
    if not db_slot or db_slot.booking_status != models.BookingStatus.modified:
        return None
    if db_slot.modified_from_start is None:
        return None

    db_slot.start = db_slot.modified_from_start
    db_slot.modified_from_start = None
    db_slot.booking_status = models.BookingStatus.booked
    db_slot.booking_tkn = None
    db_slot.booking_expires_at = None
    db.commit()
    db.refresh(db_slot)
    return db_slot


def get_expired_modifications(db: Session, now) -> list[models.Slot]:
    """retrieve all slots whose proposed modification has expired undecided"""
    return (
        db.query(models.Slot)
        .filter(models.Slot.booking_status == models.BookingStatus.modified)
        .filter(models.Slot.booking_expires_at.isnot(None))
        .filter(models.Slot.booking_expires_at < now)
        .filter(models.Slot.modified_from_start.isnot(None))
        .all()
    )


def book(db: Session, slot_id: int) -> models.Slot | None:
    """update booking status for slot of given id"""
    db_slot = get(db, slot_id)
    db_slot.booking_status = models.BookingStatus.booked
    db.commit()
    db.refresh(db_slot)
    return db_slot


def delete_all_for_appointment(db: Session, appointment_id: int):
    """delete all slots for appointment of given id"""
    return db.query(models.Slot).filter(models.Slot.appointment_id == appointment_id).delete()


def delete_all_for_subscriber(db: Session, subscriber_id: int):
    """Delete all slots by subscriber"""
    slots = get_by_subscriber(db, subscriber_id)

    for slot in slots:
        db.delete(slot)
    db.commit()

    return True


def add_attendee_to_slot(db: Session, slot_id: int, attendee: schemas.Attendee):
    """update existing slot by id and create corresponding attendee"""
    # create attendee
    db_attendee = models.Attendee(**attendee.model_dump())
    db.add(db_attendee)
    db.commit()
    db.refresh(db_attendee)
    # update slot
    db_slot = get(db, slot_id)
    # TODO: additionally handle subscriber_id here for already logged in users
    setattr(db_slot, 'attendee_id', db_attendee.id)
    db.commit()
    return db_attendee


def update(db: Session, slot_id: int, slot_update: schemas.SlotUpdate) -> models.Slot | None:
    """Update slot by id with partial SlotUpdate data (all fields optional)."""
    db_slot = get(db, slot_id)
    if not db_slot:
        return None

    update_data = slot_update.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        setattr(db_slot, key, value)
    db.commit()
    db.refresh(db_slot)
    return db_slot


def delete(db: Session, slot_id: int):
    """remove existing slot by id"""
    db_slot = get(db, slot_id)
    db.delete(db_slot)
    db.commit()
    return db_slot
