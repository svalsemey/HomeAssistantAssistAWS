"""Environment variables: boolean flags, Home Assistant URL, helper entity and skill ID."""
import pytest
from ask_sdk_core.exceptions import AskSdkException

from conftest import HOME_ASSISTANT_URL, SKILL_ID, alexa_event, lambda_context, launch_request, spoken


@pytest.mark.parametrize("value, expected", [
    ("True", True),
    ("true", True),
    (" TRUE ", True),
    ("False", False),
    ("false", False),
    ("0", False),
    ("yes", False),
    ("", False),
])
def test_flags_are_enabled_by_true_only(load_skill, value, expected):
    skill = load_skill(debug=value, ask_for_further_commands=value, suppress_greeting=value)

    assert (skill.debug, skill.ask_for_further_commands, skill.suppress_greeting) == (expected,) * 3


def test_flags_are_disabled_when_unset(skill):
    assert not any((
        skill.debug,
        skill.ask_for_further_commands,
        skill.enable_acknowledgment_sound,
        skill.home_assistant_kioskmode,
        skill.home_assistant_room_recognition,
        skill.suppress_greeting,
    ))


def test_debug_mode_never_substitutes_a_stored_token(load_skill, home_assistant):
    skill = load_skill(debug="True", home_assistant_token="long-lived-token")

    response = skill.lambda_handler(alexa_event(launch_request(), access_token=None), lambda_context())

    assert response["response"]["card"]["type"] == "LinkAccount"
    assert spoken(response) == f"<speak>{skill.strings['alexa_speak_error']}</speak>"
    home_assistant.get.assert_not_called()
    home_assistant.post.assert_not_called()


@pytest.mark.parametrize("url", [
    HOME_ASSISTANT_URL,
    f"{HOME_ASSISTANT_URL}/",
    "https://ha.example.test:8443/base",
])
def test_https_urls_are_accepted(load_skill, url):
    assert load_skill(home_assistant_url=url).home_assistant_url == url.rstrip("/")


@pytest.mark.parametrize("url", [
    "http://ha.example.test",
    "ha.example.test",
    "ftp://ha.example.test",
    "https://",
    "https://user:password@ha.example.test",
    "https://ha.example.test/?next=1",
    "https://ha.example.test/#fragment",
    "https://[ha.example.test",
])
def test_other_urls_are_ignored(load_skill, home_assistant, url):
    skill = load_skill(home_assistant_url=url)

    assert skill.home_assistant_url == ""
    assert skill.process_conversation("allume le salon", "token", {}, 5) == skill.strings["alexa_speak_error"]
    home_assistant.post.assert_not_called()


def test_helper_entity_must_be_an_entity_id(load_skill, home_assistant):
    assert load_skill(assist_input_entity="input_text.prompt").assist_input_entity == "input_text.prompt"

    skill = load_skill(assist_input_entity="../config")

    assert skill.assist_input_entity == ""
    assert skill.fetch_prompt_from_ha("token") == ""
    home_assistant.get.assert_not_called()


def test_requests_for_another_skill_are_rejected(load_skill, home_assistant):
    skill = load_skill(skill_id=SKILL_ID)

    assert "outputSpeech" in skill.lambda_handler(alexa_event(launch_request()), lambda_context())["response"]
    with pytest.raises(AskSdkException):
        skill.lambda_handler(alexa_event(launch_request(), application_id="amzn1.ask.skill.other"), lambda_context())


def test_time_left_for_home_assistant_follows_the_lambda_deadline(skill):
    from types import SimpleNamespace

    assert skill.conversation_timeout(SimpleNamespace(context=lambda_context(30))) == 30 - skill.RESPONSE_MARGIN
    assert skill.conversation_timeout(SimpleNamespace(context=lambda_context(0.5))) == skill.RESPONSE_MARGIN
    assert skill.conversation_timeout(SimpleNamespace(context=None)) == skill.DEFAULT_TIMEOUT
