# Broker Follow-Up & Renewal Tracker (MVP)

Pilot service for insurance brokers. Two features:

1. **Missed-call text-back** — Twilio posts call-status webhooks; unanswered calls get an automatic follow-up SMS.
2. **Renewal flagging** — a daily job flags policies renewing inside a configurable window (default 30 days) for the broker to review.

Design doc: [`system-design.md`](system-design.md).
Implementation plan: [`docs/superpowers/plans/2026-08-10-broker-followup-renewal-tracker.md`](docs/superpowers/plans/2026-08-10-broker-followup-renewal-tracker.md).

## Local setup

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
cp .env.example .env    # then fill it in
```

Python 3.11–3.14 all work. The pinned `sqlalchemy` and `psycopg` versions are
newer than the plan's originals specifically so the suite runs on 3.14; don't
pin them back down.

`DATABASE_URL` comes from Supabase → Project Settings → Database → Connection string → URI.
Change the scheme to `postgresql+psycopg://` and substitute your database password.

Apply the schema by pasting [`sql/schema.sql`](sql/schema.sql) into the Supabase SQL editor.

Add the pilot broker — the phone number must be the Twilio number, since that's
how an incoming webhook is matched to a broker:

```bash
.venv/Scripts/python -m scripts.create_broker "Acme Insurance" +15550001111
```

It prints the broker id you'll need for imports. Re-running is safe: it returns
the existing id rather than creating a duplicate. The equivalent SQL, if you'd
rather do it in the Supabase editor:

```sql
insert into brokers (id, name, phone_number, timezone)
values (gen_random_uuid()::text, 'Acme Insurance', '+15550001111', 'America/New_York');
```

## Try it locally in five minutes

No Twilio or Supabase account needed — SQLite is the default database, and the
renewal half of the product doesn't touch Twilio at all.

```bash
export DATABASE_URL="sqlite+pysqlite:///./local.db"
export IMPORT_API_KEY="local-key"
export DASHBOARD_PASSWORD="local-pw"

BROKER=$(.venv/Scripts/python -m scripts.create_broker "Acme Insurance" +15550001111 | tail -1)
.venv/Scripts/python -m scripts.import_csv "$BROKER" sample_data/policies_sample.csv
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

Then in another terminal:

```bash
curl -X POST localhost:8000/jobs/renewal-scan -H "X-API-Key: local-key"
```

Open http://localhost:8000/ and log in with any username and `local-pw`. Only
policies renewing inside the next 30 days appear — edit the renewal dates in
`sample_data/policies_sample.csv` and re-import to see that change.

## Rehearsing the missed-call flow (no Twilio account)

`SMS_DRY_RUN=true` swaps the Twilio client for one that logs the text instead of
sending it, and `scripts.simulate_call` posts a correctly-signed fake webhook.
Together they exercise the real signature check, broker lookup, client matching,
and message template — everything except Twilio itself.

```bash
export DATABASE_URL="sqlite+pysqlite:///./local.db"
export TWILIO_AUTH_TOKEN="local-token"   # any value; the script signs with it
export SMS_DRY_RUN="true"
export DASHBOARD_PASSWORD="local-pw"

.venv/Scripts/python -m scripts.create_broker "Acme Insurance" +15550001111
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

In another terminal — the first argument is the broker's number, the second is
the caller:

```bash
.venv/Scripts/python -m scripts.simulate_call +15550001111 +15557654321 no-answer
```

The server log then shows the text that would have gone out:

```
sms_dry_run NOT SENT to=+15557654321 body="Sorry we missed your call - this is
Acme Insurance. Reply to this text and we'll get right back to you. Reply STOP
to opt out."
```

Worth trying: pass `completed` instead of `no-answer` (no text — only missed
calls trigger one); import the sample CSV first and call from `+15551234567`
(the text becomes "Hi Dana, ..." because the number matches a known client);
re-run the same command twice (the second is a new CallSid, so it texts again —
but a genuine Twilio retry of the *same* CallSid is suppressed).

**Dry run is a rehearsal, not proof.** It cannot tell you whether your Twilio
console is wired to the webhook, whether the number can send SMS, or whether the
message actually arrives. Only the live ring-out test in **Deploy** can.
`SMS_DRY_RUN` logs at WARNING on every send so a deploy left in dry-run mode is
obvious in the logs — but check it's unset before going live.

## Run

```bash
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

- Dashboard: http://localhost:8000/ (HTTP Basic — any username, `DASHBOARD_PASSWORD` as the password)
- Health: http://localhost:8000/health
- API docs: http://localhost:8000/docs

## Tests

```bash
.venv/Scripts/python -m pytest -v
```

Tests run against in-memory SQLite and a fake SMS sender — no Twilio or Supabase
credentials needed, and no real texts are ever sent.

## Secrets and access control

Three secrets gate everything, and all three **fail closed** — if the environment
variable is missing, the corresponding surface refuses to serve rather than
running unauthenticated:

| Variable | Guards | Behaviour when unset |
|---|---|---|
| `TWILIO_AUTH_TOKEN` | `POST /webhooks/call-status` signature check | 403, ERROR log |
| `IMPORT_API_KEY` | `POST /import/policies`, `POST /jobs/renewal-scan` | 503, ERROR log |
| `DASHBOARD_PASSWORD` | `GET /`, `POST /flags/{id}/acknowledge` | 503, ERROR log |

Known pilot limitations, accepted deliberately:

- `IMPORT_API_KEY` and `DASHBOARD_PASSWORD` are single shared secrets, not
  per-broker credentials. Anyone holding the import key can import against any
  `broker_id`, and anyone holding the dashboard password sees every broker's
  flags. Fine while an operator runs imports for 1–3 brokers; both need real
  per-broker auth before brokers get direct access.

## Twilio setup

Console → Phone Numbers → your number → Voice Configuration → **Call status changes** →
`POST https://<your-host>/webhooks/call-status`.

Set `PUBLIC_BASE_URL` to the same host. It's used to reconstruct the URL Twilio signed;
without it, signature validation fails behind a proxy or load balancer.

STOP/UNSUBSCRIBE handling is done by Twilio's built-in Advanced Opt-Out — no application code required.

## Importing policies

Endpoint:

```bash
curl -X POST "https://<your-host>/import/policies?broker_id=<uuid>" \
  -H "X-API-Key: $IMPORT_API_KEY" \
  -F "file=@policies.csv"
```

Or locally:

```bash
.venv/Scripts/python -m scripts.import_csv <broker_id> sample_data/policies_sample.csv
```

Required columns: name, phone, policy type, renewal date (header aliases are accepted —
see `HEADER_ALIASES` in [`app/services/csv_import.py`](app/services/csv_import.py)).
Optional: email, premium. Re-importing updates existing rows rather than duplicating
them; unusable rows are skipped and reported in the response's `errors` list.

## Renewal scan

```bash
curl -X POST "https://<your-host>/jobs/renewal-scan" -H "X-API-Key: $IMPORT_API_KEY"
```

Optional query params: `window_days` (1–365), `broker_id`. Runs daily via the cron
service in [`render.yaml`](render.yaml). Re-running the same day is safe — a policy
that already carries a flag is never flagged again, acknowledged or not.

## Deploy

1. Push to GitHub; connect the repo in Render (it picks up `render.yaml`).
2. Fill in the `sync: false` env vars in the Render dashboard.
3. Confirm `GET https://<host>/health` returns `{"status":"ok"}`.
4. Point the Twilio status callback at the deployed URL, then call the number from a
   real phone and let it ring out. Confirm the SMS arrives and that `calls` and
   `messages` rows were written.
5. Import `sample_data/policies_sample.csv` against the pilot broker and confirm the rows land.
6. Trigger `POST /jobs/renewal-scan` manually and confirm flags appear on the dashboard.
7. Only then leave the cron service enabled.

## Scope guardrails

- Only contacts numbers that just called the broker. No cold outreach.
- Renewal output is broker-facing only — no client-facing renewal SMS.
- The system surfaces renewal dates; it makes no coverage recommendations.
