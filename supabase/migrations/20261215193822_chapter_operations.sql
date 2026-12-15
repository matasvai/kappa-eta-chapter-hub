-- Backwards-compatible additions to the invitation-only chapter workspace.
set local search_path = hub, pg_catalog;

-- Shared chapter tables
alter table events add column details text not null default '' check (length(details) <= 1600);
alter table events add column duration_minutes integer not null default 60 check (duration_minutes between 5 and 1440);
alter table events add column updated_at text;
alter table events add column revision integer not null default 0 check (revision >= 0);
alter table events add column publish_key text;
create unique index event_publication on events(author, publish_key) where publish_key is not null;
alter table responses add column for_start text;

create table event_history (
    event integer not null references events(id),
    revision integer not null,
    actor text not null references accounts(id),
    title text not null, starts text not null, place text not null,
    duration_minutes integer not null, details text not null,
    attendance_category text, academic_term text not null, excuse_event_type text not null,
    required_people text not null, scope_changed boolean not null default false,
    reason text not null, at text not null,
    primary key(event,revision)
);
create index event_history_actor on event_history(actor);

alter table chapter_resources add column revision integer not null default 0;
alter table announcements add column archived_at text;
alter table announcements add column edited_at text;
alter table announcements add column editor text references accounts(id);
create index announcement_editor on announcements(editor);
create index active_announcements on announcements(pinned desc, published desc, id desc) where archived_at is null;

-- Only store that a member read a particular version, never a second copy
-- of the update. The source record controls visibility on every request.
create table notification_reads (
    person text not null references accounts(id),
    notice text not null,
    read_at text not null,
    primary key(person, notice)
);

-- Directory contact details are opt-in and unrelated to sign-in credentials.
create table directory_contacts (
    person text primary key references accounts(id),
    email text not null default '' check (length(email) <= 254),
    phone text not null default '' check (length(phone) <= 32),
    bio text not null default '' check (length(bio) <= 160)
);

-- Hosted calendar subscriptions
create table calendar_feeds (
    person text primary key references accounts(id),
    digest text not null unique,
    created_at timestamptz not null default now()
);

-- No chapter link is configured until the administrator supplies one.
create table chapter_links (
    name text primary key check (name = 'moneyminder'),
    url text check (length(url) between 1 and 2048),
    revision integer not null check (revision > 0)
);

-- The web server is the only role permitted to read these private tables.
alter table chapter_links enable row level security;
create policy server_access on chapter_links to hub_runtime using (true) with check (true);
revoke all on chapter_links from public;
grant select, insert, update on chapter_links to hub_runtime;
alter table event_history enable row level security;
alter table notification_reads enable row level security;
alter table directory_contacts enable row level security;
alter table calendar_feeds enable row level security;
create policy server_access on event_history to hub_runtime using (true) with check (true);
create policy server_access on notification_reads to hub_runtime using (true) with check (true);
create policy server_access on directory_contacts to hub_runtime using (true) with check (true);
create policy server_access on calendar_feeds to hub_runtime using (true) with check (true);
revoke all on event_history, notification_reads, directory_contacts, calendar_feeds from public;
grant select, insert on event_history to hub_runtime;
grant select, insert, delete on notification_reads, calendar_feeds to hub_runtime;
grant select, insert, update, delete on directory_contacts to hub_runtime;
grant update (title, body, pinned, due, archived_at, edited_at, editor) on announcements to hub_runtime;
