create table if not exists brokers (
  id            text primary key,
  name          text not null,
  phone_number  text not null unique,
  timezone      text not null default 'America/New_York',
  created_at    timestamptz not null default now()
);

create table if not exists clients (
  id            text primary key,
  broker_id     text not null references brokers(id),
  full_name     text,
  phone_number  text not null,
  email         text,
  source        text not null default 'csv_import',
  created_at    timestamptz not null default now()
);
create index if not exists clients_broker_phone_idx on clients (broker_id, phone_number);

create table if not exists calls (
  id              text primary key,
  broker_id       text not null references brokers(id),
  client_id       text references clients(id),
  twilio_call_sid text not null unique,
  from_number     text not null,
  status          text not null,
  started_at      timestamptz,
  ended_at        timestamptz
);

create table if not exists messages (
  id                 text primary key,
  broker_id          text not null references brokers(id),
  client_id          text not null references clients(id),
  call_id            text references calls(id),
  direction          text not null default 'outbound',
  body               text not null,
  twilio_message_sid text,
  sent_at            timestamptz not null default now()
);
create unique index if not exists messages_call_id_key on messages (call_id);

create table if not exists policies (
  id             text primary key,
  client_id      text not null references clients(id),
  broker_id      text not null references brokers(id),
  policy_type    text not null,
  renewal_date   date not null,
  premium_amount numeric(12,2),
  imported_at    timestamptz not null default now()
);
create index if not exists policies_renewal_idx on policies (renewal_date);

create table if not exists renewal_flags (
  id          text primary key,
  policy_id   text not null references policies(id),
  flagged_at  timestamptz not null default now(),
  window_days integer not null,
  notified    boolean not null default false
);
create index if not exists renewal_flags_policy_idx on renewal_flags (policy_id);
