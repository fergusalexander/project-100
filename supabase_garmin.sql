-- Run once in the Supabase SQL editor. Tables written by garmin_sync.py, read by dashboard.html.

create table if not exists garmin_activities (
  activity_id bigint primary key,
  name        text,
  sport       text,          -- Garmin typeKey: running, trail_running, lap_swimming, open_water_swimming, cycling, strength_training...
  start_time  timestamptz,
  distance_m  double precision,
  duration_s  double precision,
  avg_hr      int,
  max_hr      int,
  elevation_m double precision,
  calories    int,
  location    text,
  event_type  text,          -- Garmin's own tag, e.g. 'race', 'training'
  is_race     boolean default false,   -- set automatically from event_type; you can also edit it by hand in the table editor
  synced_at   timestamptz default now()
);
create index if not exists garmin_activities_start_idx on garmin_activities (start_time desc);

create table if not exists garmin_records (
  type_id     int primary key,   -- Garmin personal-record type (1=1k, 2=1mi, 3=5k, 4=10k, 5=half, 6=marathon, 7=longest run ...)
  value       double precision,  -- seconds for timed records, metres for distance records
  activity_id bigint,
  achieved_at timestamptz,
  raw         jsonb,
  synced_at   timestamptz default now()
);

-- The dashboard uses the publishable key, so it can READ only.
-- garmin_sync.py writes with your service-role key, which bypasses RLS. Never put that key in a web page.
alter table garmin_activities enable row level security;
alter table garmin_records    enable row level security;
create policy "anon read" on garmin_activities for select using (true);
create policy "anon read" on garmin_records    for select using (true);

-- ── Daily recovery stats (added for the recovery card + ChatPT context) ──
create table if not exists garmin_daily (
  day                date primary key,
  resting_hr         int,
  hrv_avg            double precision,   -- last-night average, ms
  hrv_weekly_avg     double precision,
  hrv_status         text,
  sleep_s            int,
  sleep_score        int,
  body_battery_high  int,
  body_battery_low   int,
  stress_avg         int,
  steps              int,
  training_readiness int,
  raw                jsonb,
  synced_at          timestamptz default now()
);
alter table garmin_daily enable row level security;
create policy "anon read" on garmin_daily for select using (true);
