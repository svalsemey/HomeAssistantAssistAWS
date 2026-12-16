"""Optional Amazon Polly voice and the conversation kept open until the user says goodbye."""
import pytest

from conftest import alexa_event, conversation_reply, lambda_context, launch_request, query_request, spoken


def ask(skill, query="quelle est la température du salon"):
    return skill.lambda_handler(alexa_event(query_request(query)), lambda_context())


def reprompt(response):
    return response["response"]["reprompt"]["outputSpeech"]["ssml"]


def test_alexa_voice_is_kept_by_default(skill, home_assistant):
    assert "<voice" not in spoken(ask(skill))


def test_every_speech_uses_the_configured_voice(load_skill, home_assistant):
    skill = load_skill(alexa_voice="Mathieu", ask_for_further_commands="True")
    home_assistant.post.return_value = conversation_reply("Il fait 21 °C.")

    response = ask(skill)

    assert spoken(response) == '<speak><voice name="Mathieu">Il fait 21 °C.</voice></speak>'
    assert reprompt(response) in {
        f'<speak><voice name="Mathieu">{phrase}</voice></speak>' for phrase in skill.localized_items("alexa_speak_question")
    }


def test_launch_and_error_replies_use_the_voice(load_skill, home_assistant):
    skill = load_skill(alexa_voice="Mathieu")

    assert spoken(skill.lambda_handler(alexa_event(launch_request()), lambda_context())).startswith(
        '<speak><voice name="Mathieu">'
    )
    home_assistant.post.side_effect = RuntimeError("unexpected failure")
    assert spoken(ask(skill)).startswith('<speak><voice name="Mathieu">')


def test_silent_reply_stays_silent(load_skill, home_assistant):
    skill = load_skill(alexa_voice="Mathieu", suppress_greeting="True")

    response = skill.lambda_handler(alexa_event(launch_request()), lambda_context())

    assert "voice" not in str(response["response"])


@pytest.mark.parametrize("value", ["Céline", "Mathieu\"><audio src=\"x\"/>", "Rémi", "Lea Celine"])
def test_invalid_voice_names_are_ignored(load_skill, home_assistant, value):
    skill = load_skill(alexa_voice=value)

    assert skill.alexa_voice == ""
    assert "<voice" not in spoken(ask(skill))


def test_ssml_effects_unsupported_by_polly_voices_are_dropped(load_skill, home_assistant):
    skill = load_skill(alexa_voice="Mathieu")
    home_assistant.post.return_value = conversation_reply(
        '<speak><amazon:emotion name="excited" intensity="high">Bravo</amazon:emotion>, '
        '<emphasis level="strong">porte</emphasis> <say-as interpret-as="interjection">bingo</say-as> '
        '<voice name="Celine">fermée</voice>, <prosody pitch="high" rate="slow">lentement</prosody> '
        '<say-as interpret-as="digits">42</say-as></speak>',
        kind="ssml",
    )

    assert spoken(ask(skill)) == (
        '<speak><voice name="Mathieu">Bravo, porte bingo fermée, <prosody rate="slow">lentement</prosody> '
        '<say-as interpret-as="digits">42</say-as></voice></speak>'
    )


def test_ssml_effects_are_kept_with_alexa_voice(skill, home_assistant):
    home_assistant.post.return_value = conversation_reply(
        '<speak><amazon:emotion name="excited" intensity="high">Bravo</amazon:emotion></speak>', kind="ssml"
    )

    assert '<amazon:emotion name="excited" intensity="high">Bravo</amazon:emotion>' in spoken(ask(skill))


def test_conversation_stays_open_when_further_commands_are_enabled(load_skill, home_assistant):
    response = ask(load_skill(ask_for_further_commands="True"))

    assert response["response"]["shouldEndSession"] is False
    assert "reprompt" in response["response"]


@pytest.mark.parametrize("query", ["au revoir", "Au revoir Jarvis", "merci"])
def test_goodbye_closes_the_conversation(load_skill, home_assistant, query):
    response = ask(load_skill(ask_for_further_commands="True"), query)

    assert response["response"]["shouldEndSession"] is True
    home_assistant.post.assert_not_called()


def test_processing_message_uses_the_voice(load_skill):
    skill = load_skill(alexa_voice="Mathieu")

    assert skill.with_voice("<speak>Un instant.</speak>") == '<speak><voice name="Mathieu">Un instant.</voice></speak>'
    assert skill.with_voice("<speak></speak>") == "<speak></speak>"
