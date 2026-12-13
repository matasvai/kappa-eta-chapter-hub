-- Run once as the migration owner. Provision the runtime credential separately.
-- This schema is intentionally outside PostgREST's exposed schemas.
create schema hub;
revoke all on schema hub from public;
create role hub_runtime nologin noinherit;
grant usage on schema hub to hub_runtime;
set local search_path = hub, pg_catalog;

create table accounts (
    id text primary key default gen_random_uuid()::text,
    email text not null unique check (email = lower(email) and length(email) between 3 and 254),
    name text not null check (length(name) between 1 and 80),
    role text not null check (role in ('Member', 'President', 'Secretary',
        'Social Service Officer', 'Treasurer', 'Vice President', 'Scholarship Chair', 'Alumni')),
    is_admin boolean not null default false check (not is_admin or role <> 'Alumni'),
    active boolean not null default true,
    password_hash text,
    created_at timestamptz not null default now(),
    activated_at timestamptz,
    check ((password_hash is null) = (activated_at is null))
);

create table access_links (
    digest text primary key,
    person text unique references accounts(id),
    purpose text not null check (purpose in ('bootstrap','invite','reset')),
    expires_at timestamptz not null,
    check ((purpose = 'bootstrap') = (person is null))
);
create unique index one_bootstrap_link on access_links (purpose) where person is null;
create table sessions (
    digest text primary key,
    person text not null references accounts(id),
    expires_at timestamptz not null
);
create index sessions_person on sessions(person);
create index sessions_expiry on sessions(expires_at);
create table auth_limits (
    bucket text primary key,
    until_at timestamptz not null,
    attempts integer not null
);
create index auth_limits_expiry on auth_limits(until_at);
create table access_history (
    id bigint generated always as identity primary key,
    actor text not null references accounts(id),
    subject text not null references accounts(id),
    action text not null,
    at timestamptz not null default now()
);
create index access_actor on access_history(actor);
create index access_subject on access_history(subject);

-- Chapter-local scheduling uses ISO Eastern wall time. Audit stamps include offsets.
create table events (
    id integer generated always as identity primary key,
    title text not null, place text not null, starts text not null,
    author text not null references accounts(id),
    cancelled_at text, cancel_reason text,
    attendance_category text check (attendance_category in
        ('optional','chapter','formal','executive','committee','mandatory_service','elections')),
    academic_term text not null,
    excuse_event_type text not null default 'standard'
        check (excuse_event_type in ('standard','retreat','signature_philanthropy'))
);
create index events_schedule on events(starts);
create index events_author on events(author);
create table event_required (
    event integer not null references events(id),
    person text not null references accounts(id),
    primary key(event,person)
);
create index required_person on event_required(person);
create table responses (
    event integer not null references events(id),
    person text not null references accounts(id),
    value text not null check (value in ('Going','Can''t go')),
    primary key(event,person)
);
create index responses_person on responses(person);
create table marks (
    event integer not null references events(id),
    person text not null references accounts(id),
    value text not null check (value in ('Present','Late','Absent','Excused')),
    primary key(event,person)
);
create index marks_person on marks(person);
create table changes (
    id bigint generated always as identity primary key,
    event integer not null references events(id),
    person text not null references accounts(id),
    actor text not null references accounts(id),
    previous text not null, value text not null, reason text not null, at text not null
);
create index changes_lookup on changes(event,person,id desc);
create index changes_person on changes(person,id desc);
create index changes_actor on changes(actor);
create table qr_windows (
    event integer primary key references events(id),
    code text, closes_at text, check ((code is null) = (closes_at is null))
);
create table committee_reports (
    event integer primary key references events(id),
    head text not null references accounts(id), ended text, sent text, attendance text, acknowledged text
);
create index committee_head on committee_reports(head);
create table chapter_requests (
    id integer generated always as identity primary key,
    kind text not null check (kind in ('service', 'excuse')),
    person text not null references accounts(id),
    status text not null default 'Pending' check (status in ('Pending','Approved','Declined')),
    event integer references events(id), title text, minutes integer, service_date text,
    details text not null, submitted_at text not null,
    reviewed_by text references accounts(id), reviewed_at text, review_note text,
    submission_key text not null, excuse_due_at text,
    unique(person, submission_key),
    check ((kind='service' and minutes > 0 and minutes is not null and event is null)
        or (kind='excuse' and event is not null))
);
create unique index one_open_excuse on chapter_requests(person,event)
    where kind='excuse' and status in ('Pending','Approved');
create index request_event on chapter_requests(event);
create index request_reviewer on chapter_requests(reviewed_by);
create index request_queue on chapter_requests(kind,status,id desc);

create table announcements (
    id integer generated always as identity primary key,
    title text not null, body text not null, pinned boolean not null default false,
    due text, published text not null, author text not null references accounts(id)
);
create index announcements_author on announcements(author);
create table chapter_resources (
    id integer generated always as identity primary key,
    category text not null, title text not null, description text not null, url text not null,
    author text not null references accounts(id), archived integer not null default 0
);
create index resources_author on chapter_resources(author);
create table community_publications (
    id integer generated always as identity primary key,
    kind text not null check(kind in ('event','newsletter')),
    audience text not null check(audience in ('public','alumni')),
    title text not null, body text not null, place text, starts text,
    published_at text not null, withdrawn_at text, publication_key text not null unique,
    author text not null references accounts(id)
);
create index publications_author on community_publications(author);
create index publications_visibility on community_publications(audience,kind,starts)
    where withdrawn_at is null;
create table alumni_responses (
    event integer not null references community_publications(id),
    person text not null references accounts(id),
    response text not null check(response in ('Going','Maybe','Not going')),
    primary key(event,person)
);
create index alumni_response_person on alumni_responses(person);
create table alumni_interests (
    person text not null references accounts(id), interest text not null, primary key(person,interest)
);
create table personal_theme (
    person text primary key references accounts(id),
    preset text not null, primary_color text, secondary_color text
);
create table minutes_pdfs (
    id integer generated always as identity primary key,
    name text not null, data bytea not null check (octet_length(data) between 1 and 1048576)
);
create table meeting_minutes (
    event integer not null references events(id),
    revision integer not null check (revision > 0),
    state text not null check(state in ('Draft','Published')),
    body text not null, author text not null references accounts(id), saved_at text not null,
    pdf integer references minutes_pdfs(id), primary key(event,revision)
);
create index minutes_author on meeting_minutes(author);
create index minutes_pdf on meeting_minutes(pdf);

create table motions (
    id integer generated always as identity primary key,
    title text not null, author text not null references accounts(id), published text not null,
    form_id text not null unique, closed text, closed_by text references accounts(id)
);
create index motion_author on motions(author);
create index motion_closed_by on motions(closed_by);
create table motion_options (
    motion integer not null references motions(id),
    position integer not null, label text not null, primary key(motion,position)
);
create table motion_votes (
    motion integer not null, person text not null references accounts(id), position integer not null,
    primary key(motion,person), foreign key(motion,position) references motion_options(motion,position)
);
create index motion_votes_person on motion_votes(person);
create index motion_votes_option on motion_votes(motion,position);
create table formal_motions (
    motion integer primary key references motions(id), opens_at text not null, earliest_close text not null
);
create table motion_electorate (
    motion integer not null references formal_motions(motion),
    person text not null references accounts(id), primary key(motion,person)
);
create index electorate_person on motion_electorate(person);
create table officer_tasks (
    id integer generated always as identity primary key,
    title text not null, assigned text not null references accounts(id),
    due text not null, status text not null check (status in ('Open','In progress','Complete')),
    creator text not null references accounts(id), submission_key text not null,
    version integer not null default 1, source_motion integer references motions(id),
    unique(creator,submission_key)
);
create index task_assignee on officer_tasks(assigned);
create index task_source on officer_tasks(source_motion);
create table officer_task_history (
    id bigint generated always as identity primary key,
    task integer not null references officer_tasks(id),
    actor text not null references accounts(id), assigned text not null references accounts(id),
    status text not null, due text not null, note text not null, at text not null
);
create index officer_history_task on officer_task_history(task,id);
create index history_actor on officer_task_history(actor);
create index history_assigned on officer_task_history(assigned);
create table officer_handoffs (
    id integer generated always as identity primary key,
    sender text not null references accounts(id), recipient text not null references accounts(id),
    role text not null, term text not null, priorities text not null, resources text not null,
    next_steps text not null, sent_at text not null, received_at text, submission_key text not null,
    unique(sender,submission_key)
);
create index handoffs_inbox on officer_handoffs(recipient,received_at);

-- Only the server role has a policy. No browser role receives access.
do $permissions$
declare
    relation name;
begin
    for relation in select tablename from pg_tables where schemaname='hub' loop
        execute format('alter table hub.%I enable row level security', relation);
        execute format('create policy server_access on hub.%I to hub_runtime using (true) with check (true)', relation);
    end loop;
end
$permissions$;
revoke all on all tables in schema hub from public;
grant select, insert on all tables in schema hub to hub_runtime;
grant update on accounts, auth_limits, events, responses, marks, qr_windows, committee_reports,
    chapter_requests, chapter_resources, community_publications, alumni_responses,
    personal_theme, motions, motion_votes, officer_tasks, officer_handoffs to hub_runtime;
grant delete on sessions, access_links, auth_limits, event_required, alumni_interests,
    personal_theme to hub_runtime;
grant usage on all sequences in schema hub to hub_runtime;
