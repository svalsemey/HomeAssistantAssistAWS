"""End-to-end behaviour of the Lambda handler against a simulated Home Assistant."""
import json
import logging

import pytest
import requests

from conftest import (
    ACCESS_TOKEN,
    HOME_ASSISTANT_URL,
    alexa_event,
    conversation_reply,
    http_response,
    lambda_context,
    launch_request,
    query_request,
    spoken,
)

QUERY = "allume la lumière du salon"


def ask(skill, query=QUERY, **event):
    return skill.lambda_handler(alexa_event(query_request(query), **event), lambda_context())


def test_query_is_sent_to_the_configured_home_assistant(skill, home_assistant):
    ask(skill)

    home_assistant.post.assert_called_once_with(
        f"{HOME_ASSISTANT_URL}/api/conversation/process",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"},
        json={"text": QUERY},
        timeout=pytest.approx(29, abs=1),
        allow_redirects=False,
    )


@pytest.mark.parametrize("request_body", [launch_request(), query_request(QUERY)])
def test_request_without_access_token_never_reaches_home_assistant(skill, home_assistant, request_body):
    response = skill.lambda_handler(alexa_event(request_body, access_token=None), lambda_context())

    assert response["response"]["card"]["type"] == "LinkAccount"
    home_assistant.get.assert_not_called()
    home_assistant.post.assert_not_called()


def test_plain_reply_is_escaped(skill, home_assistant):
    home_assistant.post.return_value = conversation_reply('C\'est fait <audio src="https://attacker.example/a.mp3"/> & terminé')

    assert spoken(ask(skill)) == '<speak>C\'est fait audio src"https://attacker.example/a.mp3"/ &amp; terminé</speak>'


def test_ssml_reply_is_reduced_to_the_allowed_tags(skill, home_assistant):
    home_assistant.post.return_value = conversation_reply(
        '<speak>C\'est fait <break time="1s"/><audio src="https://attacker.example/a.mp3"/></speak>', kind="ssml"
    )

    assert spoken(ask(skill)) == '<speak>C\'est fait <break time="1s"/></speak>'


def test_conversation_is_scoped_to_the_alexa_session(skill, home_assistant):
    first_turn = ask(skill)
    assert first_turn["sessionAttributes"] == {"conversation_id": "conversation-1"}

    ask(skill, session_attributes=first_turn["sessionAttributes"])
    assert home_assistant.post.call_args.kwargs["json"] == {"text": QUERY, "conversation_id": "conversation-1"}

    ask(skill)
    assert home_assistant.post.call_args.kwargs["json"] == {"text": QUERY}


def test_slow_home_assistant_gets_the_timeout_reply(skill, home_assistant):
    home_assistant.post.side_effect = requests.exceptions.ReadTimeout()

    assert spoken(ask(skill)) == f"<speak>{skill.load_locale('fr-FR')['alexa_speak_timeout']}</speak>"


@pytest.mark.parametrize("reply", [
    http_response(302, "<html>redirect</html>", content_type="text/html; charset=utf-8"),
    http_response(502, "<html><title>Bad Gateway</title></html>", content_type="text/html"),
    http_response(401, "401: Unauthorized", content_type="text/plain; charset=utf-8"),
    http_response(200, "not json"),
])
def test_unexpected_replies_get_the_error_reply(skill, home_assistant, reply):
    home_assistant.post.return_value = reply

    assert spoken(ask(skill)) == f"<speak>{skill.load_locale('fr-FR')['alexa_speak_error']}</speak>"


def test_conversations_are_not_logged_by_default(skill, home_assistant, caplog):
    home_assistant.post.return_value = http_response(500, "<html>trace: salon</html>", content_type="text/html")

    with caplog.at_level(logging.DEBUG):
        ask(skill)

    assert "salon" not in caplog.text


def test_conversations_are_logged_in_debug_mode(load_skill, home_assistant, caplog):
    skill = load_skill(debug="true")

    with caplog.at_level(logging.DEBUG):
        ask(skill)

    assert QUERY in caplog.text
    assert ACCESS_TOKEN not in caplog.text


def test_pending_prompt_starts_the_conversation(skill, home_assistant):
    home_assistant.get.return_value = http_response(200, {"state": "Propose de fermer les volets"})
    home_assistant.post.return_value = conversation_reply("Je ferme les volets ?")

    response = skill.lambda_handler(alexa_event(launch_request()), lambda_context())

    home_assistant.get.assert_called_once_with(
        f"{HOME_ASSISTANT_URL}/api/states/input_text.assistant_input",
        headers={"Authorization": f"Bearer {ACCESS_TOKEN}", "Content-Type": "application/json"},
        timeout=5,
        allow_redirects=False,
    )
    assert home_assistant.post.call_args.kwargs["json"] == {"text": "Propose de fermer les volets"}
    assert spoken(response) == "<speak>Je ferme les volets ?</speak>"
    assert response["response"]["shouldEndSession"] is False


def test_launch_screen_only_refers_to_home_assistant(skill, home_assistant):
    response = skill.lambda_handler(alexa_event(launch_request(), screen=True), lambda_context())

    (directive,) = response["response"]["directives"]
    sources = [value for value in json.dumps(directive["document"]).split('"') if "://" in value]
    assert sources == [f"{HOME_ASSISTANT_URL}/lovelace"]
