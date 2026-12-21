begin;
create table public.reader_items (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  report_id text not null check (report_id ~ '^[0-9a-f]{24}$'),
  field text not null check (field ~ '^(note|saved):(interview:)?[0-9]{1,6}$'),
  body text not null check (length(body) <= 100000 and (field like 'note:%' or body in ('', '1'))),
  rev integer not null default 1 check (rev > 0),
  primary key (user_id, report_id, field)
);
alter table public.reader_items enable row level security;
revoke all on public.reader_items from public, anon, authenticated;
grant select, insert, update (body, rev) on public.reader_items to authenticated;
create policy reader_owner on public.reader_items for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
commit;
