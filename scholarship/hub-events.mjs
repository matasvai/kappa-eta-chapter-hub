// Shared fictional event rules. The server and the standalone browser demo
// supply their own fixture roster. Every entry point requires demo context.
const DEMO_DAY = '2026-09-28';
const TIME_ZONE = 'America/New_York';
const OPEN_EVENT = 'demo-chapter-meeting';
const CURRENT_CODE = '410622';
const RETIRED_CODE = '410621';
const CORRECTION_STATUSES = new Set(['present', 'late', 'absent', 'excused']);

const fail = (status, code, message) => {
  throw Object.assign(Error(message), { status, code });
};
const plain = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const validDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
  Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
const plusDays = (day, amount) => new Date(Date.parse(`${day}T12:00:00Z`) + amount * 86400000).toISOString().slice(0, 10);

function easternTime(day, time) {
  const offset = new Intl.DateTimeFormat('en-US', { timeZone: TIME_ZONE, timeZoneName: 'longOffset' })
    .formatToParts(new Date(`${day}T12:00:00Z`)).find(part => part.type === 'timeZoneName').value.replace('GMT', '');
  return new Date(`${day}T${time}:00${offset}`).toISOString();
}

function context(options = {}) {
  if (options?.demo !== true) fail(404, 'HUB_DEMO_ONLY', 'The Hub attendance demonstration is unavailable.');
  const today = options.today ?? DEMO_DAY;
  if (!validDate(today)) fail(422, 'HUB_DATE', 'Choose a valid calendar date.');
  const value = options.now ?? easternTime(DEMO_DAY, '18:15');
  const time = value instanceof Date ? value.getTime() : typeof value === 'number' ? value : Date.parse(value);
  if (!Number.isFinite(time)) fail(422, 'HUB_CLOCK', 'The demonstration clock is unavailable.');
  const members = options.members || [];
  const people = members.filter(person => person.role === 'member' && person.active !== false)
    .map(({ id, name }) => ({ id, name }));
  return { today, time, at: new Date(time).toISOString(), people };
}

function knownPerson(person) {
  if (!person?.id || person.active === false || !['member', 'chair'].includes(person.role))
    fail(403, 'HUB_ACCOUNT', 'Use an active demonstration account.');
}

function memberPerson(person, people) {
  knownPerson(person);
  const record = people.find(entry => entry.id === person.id);
  if (person.role !== 'member' || !record)
    fail(403, 'HUB_MEMBER_ONLY', 'Use a fictional member account to check in.');
  return record;
}

function attendanceOfficer(person) {
  knownPerson(person);
  // The existing fictional Chair persona simulates the Secretary only in
  // this module. This does not grant production attendance permissions.
  if (person.role !== 'chair')
    fail(403, 'HUB_ATTENDANCE_OFFICER', 'Only the demonstration attendance officer can manage attendance.');
}

function fixtures() {
  const later = plusDays(DEMO_DAY, 3);
  return [
    { id: OPEN_EVENT, title: 'Chapter meeting', date: DEMO_DAY, timeLabel: '6:00–7:00 PM',
      startsAt: easternTime(DEMO_DAY, '18:00'), endsAt: easternTime(DEMO_DAY, '19:00'),
      timeZone: TIME_ZONE, location: 'Chapter room · fictional',
      description: 'A fictional chapter event for trying member check-in and Secretary corrections.',
      opensAt: easternTime(DEMO_DAY, '17:45'), closesAt: easternTime(DEMO_DAY, '19:00') },
    { id: 'demo-service-planning', title: 'Service planning', date: later, timeLabel: '5:00–6:00 PM',
      startsAt: easternTime(later, '17:00'), endsAt: easternTime(later, '18:00'),
      timeZone: TIME_ZONE, location: 'Meeting room · fictional',
      description: 'A fictional upcoming event. Its attendance window has not opened.',
      opensAt: easternTime(later, '16:45'), closesAt: easternTime(later, '18:00') },
  ];
}

function findEvent(eventId) {
  const event = fixtures().find(item => item.id === eventId);
  if (!event) fail(404, 'HUB_EVENT', 'Event not found.');
  return event;
}

function eventRecords(state, eventId) {
  if (!plain(state)) fail(503, 'HUB_STATE', 'Attendance records are unavailable.');
  const store = state.hubAttendance;
  if (store === undefined) return { revision: 0, records: {}, history: [] };
  if (!plain(store) || store.schema !== 1 || !plain(store.events))
    fail(503, 'HUB_STATE', 'Attendance records are unavailable.');
  const stored = store.events[eventId];
  if (stored === undefined) return { revision: 0, records: {}, history: [] };
  if (!plain(stored) || !Number.isSafeInteger(stored.revision) || stored.revision < 0 ||
      !plain(stored.records) || !Array.isArray(stored.history))
    fail(503, 'HUB_STATE', 'Attendance records are unavailable.');
  return stored;
}

function checkInStatus(event, time) {
  if (time < Date.parse(event.opensAt)) return 'upcoming';
  return time < Date.parse(event.closesAt) ? 'open' : 'closed';
}

function ownAttendance(record) {
  if (!record) return null;
  return { status: record.status, source: record.source, checkedInAt: record.checkedInAt,
    updatedAt: record.updatedAt, reason: record.reason || null };
}

function eventView(state, event, person, clock) {
  const stored = eventRecords(state, event.id);
  const status = checkInStatus(event, clock.time);
  const { opensAt, closesAt, ...details } = event;
  return { ...details, demo: true, canManageAttendance: person.role === 'chair',
    checkIn: { status, opensAt, closesAt,
      ...(event.id === OPEN_EVENT && status === 'open' ? { sampleCode: CURRENT_CODE } : {}) },
    yourAttendance: ownAttendance(stored.records[person.id]) };
}

const version = (state, eventId, stored) =>
  `hub-demo-v1:${eventId}:${stored.revision}${state.hubAttendanceGeneration ? ":" + state.hubAttendanceGeneration : ""}`;

function commit(state, eventId, stored, person, record, reason, clock) {
  const previous = stored.records[record.memberId];
  const next = { revision: stored.revision + 1,
    records: { ...stored.records, [record.memberId]: record },
    history: [...stored.history, { id: globalThis.crypto.randomUUID(), eventId, memberId: record.memberId,
      actorId: person.id, actorName: person.name || 'Demonstration officer',
      action: record.source === 'self-check-in' ? 'check-in' : 'correction',
      previousStatus: previous?.status || 'not_recorded', status: record.status,
      reason, at: clock.at }] };
  state.hubAttendance = { schema: 1, events: { ...(state.hubAttendance?.events || {}), [eventId]: next } };
}

export function hubWeekEvents(state, person, options = {}) {
  const clock = context(options);
  knownPerson(person);
  const weekday = new Date(clock.today + 'T12:00:00Z').getUTCDay();
  const weekStart = plusDays(clock.today, -((weekday + 6) % 7)), weekEnd = plusDays(weekStart, 6);
  return { demo: true, today: clock.today, demoNow: clock.at, weekStart, weekEnd,
    events: fixtures().filter(event => event.date >= weekStart && event.date <= weekEnd)
      .map(event => eventView(state, event, person, clock)) };
}

export function hubEvent(state, eventId, person, options = {}) {
  const clock = context(options);
  knownPerson(person);
  return eventView(state, findEvent(eventId), person, clock);
}

export function checkInHubEvent(state, eventId, person, input, options = {}) {
  const clock = context(options), member = memberPerson(person, clock.people), event = findEvent(eventId);
  if (!plain(input) || Object.keys(input).join(',') !== 'code' || typeof input.code !== 'string' || !/^\d{6}$/.test(input.code))
    fail(422, 'HUB_INVALID_CODE', 'Enter the six-digit event code.');
  if (event.id === OPEN_EVENT && input.code === RETIRED_CODE)
    fail(410, 'HUB_CODE_EXPIRED', 'That code has expired. Use the current code shown for this demonstration.');
  const status = checkInStatus(event, clock.time);
  if (status === 'upcoming') fail(409, 'HUB_CHECKIN_NOT_OPEN', 'Check-in has not opened for this event.');
  if (status === 'closed') fail(410, 'HUB_CODE_EXPIRED', 'The check-in window has closed. Ask the attendance officer for a correction.');
  if (event.id !== OPEN_EVENT || input.code !== CURRENT_CODE)
    fail(422, 'HUB_INVALID_CODE', 'That code does not match this event.');
  const stored = eventRecords(state, event.id), existing = stored.records[member.id];
  if (existing) {
    if (!['present', 'late'].includes(existing.status))
      fail(409, 'HUB_ATTENDANCE_RECORDED', 'The attendance officer has already recorded your status. Ask them for a correction.');
    return { event: eventView(state, event, person, clock), attendance: ownAttendance(existing), alreadyCheckedIn: true };
  }
  const record = { memberId: member.id, name: member.name, status: 'present', source: 'self-check-in',
    checkedInAt: clock.at, updatedAt: clock.at, updatedBy: person.id, reason: '' };
  commit(state, event.id, stored, person, record, '', clock);
  return { event: eventView(state, event, person, clock), attendance: ownAttendance(record), alreadyCheckedIn: false };
}

export function hubAttendance(state, eventId, officer, options = {}) {
  const clock = context(options);
  attendanceOfficer(officer);
  const event = findEvent(eventId), stored = eventRecords(state, eventId);
  return { event: eventView(state, event, officer, clock), version: version(state, eventId, stored),
    rows: clock.people.map(person => ({ memberId: person.id, name: person.name,
      status: stored.records[person.id]?.status || 'not_recorded',
      source: stored.records[person.id]?.source || null,
      checkedInAt: stored.records[person.id]?.checkedInAt || null,
      updatedAt: stored.records[person.id]?.updatedAt || null,
      reason: stored.records[person.id]?.reason || '' })),
    history: [...stored.history].reverse().map(entry => ({ ...entry })) };
}

export function correctHubAttendance(state, eventId, officer, input, options = {}) {
  const clock = context(options);
  attendanceOfficer(officer);
  const event = findEvent(eventId), stored = eventRecords(state, eventId);
  if (!plain(input) || Object.keys(input).sort().join(',') !== 'memberId,reason,status,version')
    fail(422, 'HUB_CORRECTION', 'Submit the member, attendance status, reason, and current version.');
  if (input.version !== version(state, eventId, stored))
    fail(409, 'HUB_STALE_ATTENDANCE', 'Attendance changed. Reload the list before saving a correction.');
  const member = clock.people.find(person => person.id === input.memberId);
  if (!member) fail(404, 'HUB_MEMBER', 'Demonstration member not found.');
  if (!CORRECTION_STATUSES.has(input.status)) fail(422, 'HUB_STATUS', 'Choose present, late, absent, or excused.');
  const reason = typeof input.reason === 'string' ? input.reason.trim() : '';
  if (reason.length < 5 || reason.length > 1000 || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(reason))
    fail(422, 'HUB_REASON', 'Explain the correction in 5–1,000 characters.');
  if (checkInStatus(event, clock.time) === 'upcoming')
    fail(409, 'HUB_CHECKIN_NOT_OPEN', 'Attendance cannot be recorded before this event opens.');
  const previous = stored.records[member.id];
  if (previous?.status === input.status) fail(422, 'HUB_NO_CHANGE', 'Choose a status different from the recorded attendance.');
  const record = { memberId: member.id, name: member.name, status: input.status, source: 'officer-correction',
    checkedInAt: previous?.checkedInAt || null, updatedAt: clock.at, updatedBy: officer.id, reason };
  commit(state, eventId, stored, officer, record, reason, clock);
  return hubAttendance(state, eventId, officer, options);
}
