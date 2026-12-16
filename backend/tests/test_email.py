from __future__ import annotations

import json

import httpx
import pytest
import respx
from pydantic import ValidationError

from dogeapi.email import NoopMailer, SequenzyMailer, build_mailer, send_email_verification
from dogeapi.email.adapter import SEQUENZY_SEND_URL
from dogeapi.settings import Settings


def test_build_mailer_returns_noop_when_feature_disabled() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=False,
        EMAIL_PROVIDER="sequenzy",
        SEQUENZY_API_KEY="seq_live_test_key",
    )

    assert isinstance(build_mailer(settings), NoopMailer)


def test_build_mailer_returns_sequenzy_when_configured() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        SEQUENZY_API_KEY="seq_live_test_key",
    )

    assert isinstance(build_mailer(settings), SequenzyMailer)


def test_sequenzy_mailer_requires_api_key() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        SEQUENZY_API_KEY="",
    )

    with pytest.raises(RuntimeError, match="SEQUENZY_API_KEY"):
        SequenzyMailer(settings)


def test_settings_require_sequenzy_key_outside_tests() -> None:
    with pytest.raises(ValidationError, match="SEQUENZY_API_KEY"):
        Settings(
            APP_ENV="development",
            FEATURE_EMAIL_DELIVERY=True,
            EMAIL_PROVIDER="sequenzy",
            SEQUENZY_API_KEY="",
        )

    settings = Settings(
        APP_ENV="development",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        SEQUENZY_API_KEY="seq_live_test_key",
    )
    assert settings.EMAIL_PROVIDER == "sequenzy"


@pytest.mark.asyncio
async def test_sequenzy_mailer_posts_transactional_payload() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        EMAIL_FROM="AI Template <noreply@example.com>",
        SEQUENZY_API_KEY="seq_live_test_key",
    )
    mailer = SequenzyMailer(settings)

    with respx.mock(assert_all_called=True) as router:
        route = router.post(SEQUENZY_SEND_URL).mock(
            return_value=httpx.Response(
                200,
                json={"success": True, "emailSendId": "send_123", "emailType": "transactional"},
            )
        )

        await mailer.send(
            to="user@example.com",
            subject="Verify your email",
            html="<p>Hello</p>",
            text="Hello",
        )

        assert route.call_count == 1
        request = route.calls[0].request
        assert request.headers["authorization"] == "Bearer seq_live_test_key"
        assert request.headers["content-type"] == "application/json"
        assert json.loads(request.content) == {
            "to": "user@example.com",
            "subject": "Verify your email",
            "body": "<p>Hello</p>",
            "from": "AI Template <noreply@example.com>",
        }


@pytest.mark.asyncio
async def test_sequenzy_mailer_escapes_text_fallback_when_html_empty() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        EMAIL_FROM="",
        SEQUENZY_API_KEY="seq_live_test_key",
    )
    mailer = SequenzyMailer(settings)

    with respx.mock(assert_all_called=True) as router:
        route = router.post(SEQUENZY_SEND_URL).mock(
            return_value=httpx.Response(200, json={"success": True, "emailSendId": "send_456"})
        )

        await mailer.send(
            to="user@example.com",
            subject="Plain text",
            html="",
            text="Use code <1234>",
        )

        payload = json.loads(route.calls[0].request.content)
        assert payload == {
            "to": "user@example.com",
            "subject": "Plain text",
            "body": "<pre>Use code &lt;1234&gt;</pre>",
        }


@pytest.mark.asyncio
async def test_sequenzy_mailer_raises_on_api_error() -> None:
    settings = Settings(
        APP_ENV="test",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        SEQUENZY_API_KEY="seq_live_secret_value",
    )
    mailer = SequenzyMailer(settings)

    with respx.mock(assert_all_called=True) as router:
        router.post(SEQUENZY_SEND_URL).mock(
            return_value=httpx.Response(401, json={"success": False, "error": "Invalid API key"})
        )

        with pytest.raises(RuntimeError, match=r"401.*Invalid API key") as exc_info:
            await mailer.send(to="user@example.com", subject="Test", html="<p>Hi</p>")

        assert "seq_live_secret_value" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_send_email_verification_uses_sequenzy_provider() -> None:
    settings = Settings(
        APP_ENV="test",
        APP_NAME="Acme SaaS",
        FEATURE_EMAIL_DELIVERY=True,
        EMAIL_PROVIDER="sequenzy",
        EMAIL_FROM="Acme <noreply@example.com>",
        SEQUENZY_API_KEY="seq_live_test_key",
    )

    with respx.mock(assert_all_called=True) as router:
        route = router.post(SEQUENZY_SEND_URL).mock(
            return_value=httpx.Response(200, json={"success": True, "emailSendId": "send_789"})
        )

        await send_email_verification(settings, to="alice@example.com", link="https://app.example.com/verify?t=abc")

        payload = json.loads(route.calls[0].request.content)
        assert payload["to"] == "alice@example.com"
        assert payload["subject"] == "Confirm your Acme SaaS account"
        assert "https://app.example.com/verify?t=abc" in payload["body"]
