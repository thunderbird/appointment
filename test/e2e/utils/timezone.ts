const wallParts = (date: Date, timeZone: string) => Object.fromEntries(
  new Intl.DateTimeFormat('en-US', {
    timeZone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).formatToParts(date).map(({ type, value }) => [type, value]),
);

const offsetMs = (date: Date, timeZone: string) => {
  const p = wallParts(date, timeZone);
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute) - date.getTime();
};

/**
 * Convert a booking slot ('event-YYYY-MM-DD HH:mm', wall-clock time in fromTz) into the
 * bookings list label format in toTz, e.g. '01/23/2026, 5:00 PM'.
 */
export const convertSlotToTimeZone = (slot: string, fromTz: string, toTz: string): string => {
  const [date, time] = slot.substring(6).split(' ');
  const [y, mo, d] = date.split('-').map(Number);
  const [h, mi] = time.split(':').map(Number);
  const wall = Date.UTC(y, mo - 1, d, h, mi);
  // Second pass corrects the offset when the first guess lands across a DST change.
  let instant = new Date(wall - offsetMs(new Date(wall), fromTz));
  instant = new Date(wall - offsetMs(instant, fromTz));

  // Build the label by hand: newer ICU puts a narrow no-break space before AM/PM.
  const p = wallParts(instant, toTz);
  const hour = +p.hour;
  return `${p.month}/${p.day}/${p.year}, ${hour % 12 || 12}:${p.minute} ${hour < 12 ? 'AM' : 'PM'}`;
};
