OPT_OUT_SENTENCE = "Reply STOP to opt out."


def first_name(full_name: str | None) -> str | None:
    """Return the leading token of a name, or None when there isn't one."""
    if not full_name or not full_name.strip():
        return None
    return full_name.strip().split()[0]


def missed_call_body(broker_name: str, client_full_name: str | None) -> str:
    """Build the missed-call follow-up SMS.

    Compliance: names the business, references the call the recipient just
    made, and carries an opt-out instruction. No promotional content.
    """
    name = first_name(client_full_name)
    greeting = f"Hi {name}, sorry" if name else "Sorry"
    return (
        f"{greeting} we missed your call - this is {broker_name}. "
        f"Reply to this text and we'll get right back to you. {OPT_OUT_SENTENCE}"
    )
