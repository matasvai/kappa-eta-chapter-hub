-- Only one activated chapter administrator. Leadership transitions update
-- the owner and the successor atomically, without reassigning past authors.
create unique index single_chapter_admin on hub.accounts (is_admin) where is_admin;
alter table hub.accounts add constraint admin_must_be_active
    check (not is_admin or (active and activated_at is not null));
alter table hub.accounts add column reminder_minutes integer not null default 30
    check (reminder_minutes in (0,15,30,60,1440));
