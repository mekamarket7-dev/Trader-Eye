import base64

import pytest

from trader_eye_agent.secret_store import validate_cloud_hmac_secret


def test_cloud_hmac_secret_requires_at_least_32_decoded_bytes():
    value = base64.b64encode(b"x" * 32).decode()
    assert validate_cloud_hmac_secret(value) == b"x" * 32


def test_cloud_hmac_secret_rejects_invalid_base64_and_short_values():
    with pytest.raises(ValueError, match="valid base64"):
        validate_cloud_hmac_secret("not base64!")
    with pytest.raises(ValueError, match="at least 32 bytes"):
        validate_cloud_hmac_secret(base64.b64encode(b"short").decode())
