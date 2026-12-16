"""Shared fixtures: the Lambda module is loaded with a controlled environment and a simulated Home Assistant."""
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lambda_functions"))

HOME_ASSISTANT_URL = "https://ha.example.test"
ACCESS_TOKEN = "linked-account-token"
SKILL_ID = "amzn1.ask.skill.00000000-0000-0000-0000-000000000000"
# Every environment variable read by the Lambda module, cleared before each load
SKILL_VARIABLES = (
    "alexa_voice",
    "ask_for_further_commands",
    "assist_input_entity",
    "debug",
    "enable_acknowledgment_sound",
    "home_assistant_agent_id",
    "home_assistant_dashboard",
    "home_assistant_kioskmode",
    "home_assistant_language",
    "home_assistant_room_recognition",
    "home_assistant_token",
    "home_assistant_url",
    "skill_id",
    "suppress_greeting",
)


@pytest.fixture
def load_skill(monkeypatch):
    """Return a loader that imports the Lambda module with the given environment variables."""

    def load(**environment):
        for name in SKILL_VARIABLES:
            monkeypatch.delenv(name, raising=False)
        for name, value in {"home_assistant_url": HOME_ASSISTANT_URL, **environment}.items():
            monkeypatch.setenv(name, value)
        import lambda_function

        return importlib.reload(lambda_function)

    return load


@pytest.fixture
def skill(load_skill):
    """The Lambda module loaded with its default configuration."""
    return load_skill()


@pytest.fixture
def home_assistant(monkeypatch):
    """Replace the HTTP calls to Home Assistant; the helper state is missing unless a test sets it."""
    server = SimpleNamespace(
        get=Mock(return_value=http_response(404, {"message": "Entity not found."})),
        post=Mock(return_value=conversation_reply("OK")),
    )
    monkeypatch.setattr(requests, "get", server.get)
    monkeypatch.setattr(requests, "post", server.post)
    return server


def http_response(status, body, content_type="application/json"):
    """Build the response of a simulated Home Assistant endpoint."""
    text = body if isinstance(body, str) else json.dumps(body)
    return Mock(status_code=status, headers={"Content-Type": content_type}, text=text, json=lambda: json.loads(text))


def conversation_reply(speech, kind="plain", conversation_id="conversation-1"):
    """Build a successful reply of the conversation API carrying plain or SSML speech."""
    return http_response(200, {
        "response": {"response_type": "action_done", "speech": {kind: {"speech": speech}}, "data": {}},
        "conversation_id": conversation_id,
    })


def alexa_event(request, *, access_token=ACCESS_TOKEN, locale="fr-FR", application_id=SKILL_ID, screen=False, session_attributes=None):
    """Build the request envelope Alexa sends to the Lambda function."""
    user = {"userId": "amzn1.ask.account.test"}
    if access_token:
        user["accessToken"] = access_token
    return {
        "version": "1.0",
        "session": {
            "new": session_attributes is None,
            "sessionId": "amzn1.echo-api.session.test",
            "application": {"applicationId": application_id},
            "attributes": session_attributes or {},
            "user": user,
        },
        "context": {
            "System": {
                "application": {"applicationId": application_id},
                "user": user,
                "device": {
                    "deviceId": "amzn1.ask.device.test",
                    "supportedInterfaces": {"Alexa.Presentation.APL": {}} if screen else {},
                },
                "apiEndpoint": "https://api.eu.amazonalexa.com",
                "apiAccessToken": "alexa-api-token",
            }
        },
        "request": {"requestId": "amzn1.echo-api.request.test", "timestamp": "2026-01-01T12:00:00Z", "locale": locale, **request},
    }


def launch_request():
    """The request sent when the skill is opened without a question."""
    return {"type": "LaunchRequest"}


def query_request(query):
    """The request carrying a sentence spoken to the skill."""
    return {
        "type": "IntentRequest",
        "intent": {
            "name": "GptQueryIntent",
            "confirmationStatus": "NONE",
            "slots": {"query": {"name": "query", "value": query, "confirmationStatus": "NONE"}},
        },
    }


def lambda_context(remaining_seconds=30):
    """Build the context AWS Lambda passes to the handler."""
    return SimpleNamespace(get_remaining_time_in_millis=lambda: remaining_seconds * 1000)


def spoken(response):
    """Return the SSML Alexa is asked to speak."""
    return response["response"]["outputSpeech"]["ssml"]
