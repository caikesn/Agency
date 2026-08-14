"""Post a correctly-signed fake Twilio call-status webhook at a running server.

    python -m scripts.simulate_call <broker_number> <caller_number> [status] [url]

Defaults: status "no-answer", url http://localhost:8000/webhooks/call-status.

Signs the request with TWILIO_AUTH_TOKEN exactly as Twilio would, so this
exercises the real signature check, the real broker lookup, and the real
service - everything except Twilio itself.

Pair it with SMS_DRY_RUN=true to see the text that would have been sent
without sending one. This is a rehearsal, not a substitute for the live
ring-out test: it cannot tell you whether your Twilio console is wired up,
whether the number can receive SMS, or whether the message actually arrives.
"""

import sys
import urllib.error
import urllib.parse
import urllib.request
from uuid import uuid4

from twilio.request_validator import RequestValidator

from app.config import get_settings

DEFAULT_URL = "http://localhost:8000/webhooks/call-status"


def main(argv: list[str]) -> int:
    if not 3 <= len(argv) <= 5:
        print(__doc__)
        return 2

    broker_number, caller_number = argv[1], argv[2]
    status = argv[3] if len(argv) >= 4 else "no-answer"
    url = argv[4] if len(argv) == 5 else DEFAULT_URL

    auth_token = get_settings().twilio_auth_token
    if not auth_token.strip():
        print("TWILIO_AUTH_TOKEN is not set - the server would reject this with a 403.")
        print("Set it to any value locally; this script signs with the same one.")
        return 1

    form = {
        "CallSid": f"CA{uuid4().hex}",
        "From": caller_number,
        "To": broker_number,
        "CallStatus": status,
    }
    signature = RequestValidator(auth_token).compute_signature(url, form)
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(form).encode(),
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Twilio-Signature": signature,
        },
    )

    print(f"POST {url}\n  {form}")
    try:
        with urllib.request.urlopen(request) as response:
            print(f"-> {response.status} (check the server log for the outcome)")
    except urllib.error.HTTPError as error:
        body = error.read().decode(errors="replace").strip()
        print(f"-> {error.code} {body}")
        if error.code == 403:
            print("   Signature rejected. If PUBLIC_BASE_URL is set, the server signs")
            print("   against that host - pass a matching url as the 4th argument.")
        if error.code == 404:
            print("   No broker has that phone number. Check scripts.create_broker.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
