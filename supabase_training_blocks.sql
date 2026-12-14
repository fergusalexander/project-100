-- Run once in the Supabase SQL editor. Stores blocks built with ChatPT from dashboard.html.
create table if not exists training_blocks (
  id          uuid primary key,
  name        text not null,
  sport       text not null,
  goal        text,
  weeks       int,
  target_date date,
  plan        jsonb not null,
  context     jsonb,
  created_at  timestamptz default now()
);

-- Matches how your other tables work today (publishable key, no auth).
alter table training_blocks enable row level security;
create policy "anon read"   on training_blocks for select using (true);
create policy "anon insert" on training_blocks for insert with check (true);
