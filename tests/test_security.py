from hermes_crosmos.security import redact_secrets


def test_redact_secrets_removes_api_keys_and_bearer_tokens():
    text = "key=csk_live_super_secret Authorization: Bearer eyJhbGciOiJIUzI1Ni.test.sig"

    redacted = redact_secrets(text)

    assert "csk_live_super_secret" not in redacted
    assert "eyJhbGciOiJIUzI1Ni.test.sig" not in redacted
    assert redacted == "key=csk_[REDACTED] Authorization: Bearer [REDACTED]"
