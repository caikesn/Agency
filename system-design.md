# System Design: Broker Follow-Up & Renewal Tracker (MVP)

## 1. Purpose

Two features for an insurance broker pilot:

1. **Missed-call text-back** — when an inbound call to the broker goes unanswered, automatically send a follow-up SMS.
2. **Renewal reminder flagging** — scan a broker's client list daily and flag any policy renewals coming up within a configurable window (default 30 days), so the broker can reach out proactively.

This is a pilot/MVP for validation with 1–3 real brokers, not a production platform yet. Favor simple, working, and easy to change over clever or fully generalized.

**Explicitly out of scope for this version:**
- Voice AI / AI answering calls
- Cold outreach to new prospects (this only ever contacts people already in the broker's own lead/client list)
- Live AMS/CRM integration (renewal data comes from a manual CSV import for now)
- Any automated "you should upsell this client" recommendation — the system only surfaces the renewal date; the broker makes the judgment call

## 2. Tech Stack

| Layer | Choice | Notes |
|---|---|---|
| Backend | Python, FastAPI | Webhook receiver + scheduled job |
| Database | Supabase (Postgres) | Free tier is fine for pilot scale |
| SMS/Voice | Twilio | Call status webhooks + SMS send |
| Hosting | Render or Railway | Free/cheap tier sufficient for pilot |
| Scheduling | Supabase pg_cron OR simple hosted cron job | Daily renewal scan |

## 3. Data Model

```
brokers
  id (pk)
  name
  phone_number          -- the Twilio-forwarded business number
  timezone
  created_at

clients
  id (pk)
  broker_id (fk -> brokers.id)
  full_name
  phone_number
  email
  source                -- e.g. "inbound_call", "csv_import"
  created_at

calls
  id (pk)
  broker_id (fk)
  client_id (fk, nullable)   -- null if caller not yet matched to a known client
  twilio_call_sid
  from_number
  status                     -- e.g. "no-answer", "busy", "completed"
  started_at
  ended_at

messages
  id (pk)
  broker_id (fk)
  client_id (fk)
  call_id (fk, nullable)     -- links back to the missed call that triggered this, if applicable
  direction                  -- "outbound" | "inbound"
  body
  twilio_message_sid
  sent_at

policies
  id (pk)
  client_id (fk)
  broker_id (fk)
  policy_type            -- e.g. "home", "auto", "commercial"
  renewal_date
  premium_amount          -- nullable, optional
  imported_at

renewal_flags
  id (pk)
  policy_id (fk)
  flagged_at
  window_days             -- how many days out it was when flagged (e.g. 30)
  notified                -- boolean, has broker been notified of this flag
```

## 4. Feature 1: Missed-Call Text-Back

**Flow:**
1. Broker's business number is Twilio-forwarded (or Twilio is the primary number).
2. Twilio sends a status callback webhook to `/webhooks/call-status` when a call completes.
3. Backend checks `CallStatus` — if it's `no-answer`, `busy`, or `failed` (i.e. not `completed`), treat as missed.
4. Look up caller's number against `clients` table for this broker.
   - If matched → personalize the message ("Hi [Name], sorry we missed you...")
   - If not matched → generic message, and create a new `clients` row with `source = "inbound_call"`
5. Send SMS via Twilio, log it in `messages`, link to the `calls` row.
6. Log the trigger event clearly (call SID, timestamp, match status) — this is the compliance audit trail showing the text was triggered by a genuine contact attempt, not cold outreach.

**Key endpoint:**
```
POST /webhooks/call-status
  - Verify Twilio signature (X-Twilio-Signature header) before processing
  - Parse CallSid, From, CallStatus
  - If missed: trigger SMS flow above
```

**Message template requirements (compliance):**
- Identify the business by name
- Include an opt-out instruction (e.g. "Reply STOP to opt out")
- Keep content tied to the fact they called — no unrelated promotional content in this message

## 5. Feature 2: Renewal Reminder Flagging

**Flow (MVP version — manual CSV import, no live AMS integration):**
1. Broker exports their client/policy list as CSV (name, phone, policy type, renewal date — minimum fields).
2. Simple import script/endpoint parses CSV, upserts into `clients` and `policies` tables.
3. Daily scheduled job runs:
   ```sql
   SELECT * FROM policies
   WHERE renewal_date - CURRENT_DATE <= 30
     AND renewal_date >= CURRENT_DATE
     AND id NOT IN (SELECT policy_id FROM renewal_flags WHERE notified = true)
   ```
4. For each match, create a `renewal_flags` row and notify the broker (start simple: an email digest or a row in a dashboard table — not a client-facing SMS yet, since this is broker-facing internal flagging, not outreach).

**Note on scope:** this system only flags *that* a renewal is approaching. It does not (yet) attempt to recommend additional coverage — that judgment stays with the broker.

## 6. Environment Variables

```
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE_NUMBER=
SUPABASE_URL=
SUPABASE_SERVICE_KEY=
RENEWAL_WINDOW_DAYS=30   -- default, configurable per broker later
```

## 7. Build Order

1. Supabase schema — create all tables above.
2. Twilio webhook handler (`/webhooks/call-status`) — log missed calls, send SMS, write to `messages`.
3. Manual test: call the Twilio number from a phone, let it ring out, confirm SMS arrives and rows are logged correctly.
4. CSV import endpoint/script for `policies` + `clients`.
5. Daily renewal scan job — start as a manually-triggered endpoint for testing, then move to a real cron schedule once confirmed working.
6. Minimal dashboard (even a basic table view) so the broker can see: recent missed-call texts sent, and current renewal flags.

## 8. Open Questions to Resolve Before/During Build

- Exact CSV column format — depends on what the pilot broker's AMS actually exports; adjust the import parser once you see a real sample.
- Where the renewal notification should land for the broker (email digest vs. dashboard vs. both) — confirm with the pilot broker what they'd actually check daily.
- Whether "matched client" SMS personalization needs a fallback for common name-mismatch issues (e.g. joint policyholders, business names vs. contact names).
