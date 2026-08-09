from app.messaging import OPT_OUT_SENTENCE, first_name, missed_call_body


def test_first_name_takes_leading_token() -> None:
    assert first_name("Dana Reyes") == "Dana"
    assert first_name("  Dana  ") == "Dana"
    assert first_name(None) is None
    assert first_name("") is None


def test_body_is_personalized_when_name_known() -> None:
    body = missed_call_body("Acme Insurance", "Dana Reyes")
    assert body.startswith("Hi Dana,")
    assert "Acme Insurance" in body
    assert body.endswith(OPT_OUT_SENTENCE)


def test_body_is_generic_when_name_unknown() -> None:
    body = missed_call_body("Acme Insurance", None)
    assert "Hi " not in body
    assert "Acme Insurance" in body
    assert body.endswith(OPT_OUT_SENTENCE)


def test_body_fits_in_a_reasonable_sms_length() -> None:
    assert len(missed_call_body("Acme Insurance", "Dana Reyes")) <= 320
