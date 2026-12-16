"""Locale files are data: they can only supply the known strings."""
import re
import shutil
from pathlib import Path

import pytest

from conftest import HOME_ASSISTANT_URL, alexa_event, lambda_context, launch_request, spoken

# Markup allowed in a locale string: the <speak> envelope of the progressive response
FOREIGN_MARKUP = re.compile(r"</?(?!speak>)\w")


@pytest.fixture
def locale_directory(skill, tmp_path, monkeypatch):
    """Point the skill to a scratch locale directory that only holds the default locale."""
    directory = tmp_path / "package" / "locale"
    directory.mkdir(parents=True)
    shutil.copy(skill.LOCALE_DIR / f"{skill.DEFAULT_LOCALE}.lang", directory)
    monkeypatch.setattr(skill, "LOCALE_DIR", directory)
    skill.load_locale.cache_clear()
    return directory


def shipped_locales(skill):
    return sorted(skill.LOCALE_DIR.glob("*.lang"))


def entries(path):
    """Parse a locale file the way the skill does, without filtering the keys."""
    lines = (line.strip().partition("=") for line in path.read_text(encoding="utf-8").splitlines())
    return {name: value for name, separator, value in lines if separator}


def test_default_locale_defines_every_string(skill):
    assert entries(skill.LOCALE_DIR / f"{skill.DEFAULT_LOCALE}.lang").keys() == skill.LOCALE_KEYS


def test_shipped_locales_only_define_known_strings(skill):
    assert shipped_locales(skill)
    for path in shipped_locales(skill):
        assert entries(path).keys() <= skill.LOCALE_KEYS, path.name


def test_shipped_locales_carry_no_markup_but_the_speak_envelope(skill):
    for path in shipped_locales(skill):
        for name, value in entries(path).items():
            assert not FOREIGN_MARKUP.search(value), f"{path.name}: {name}"


def test_unknown_keys_cannot_override_the_configuration(skill, locale_directory):
    (locale_directory / "xx-XX.lang").write_text(
        "home_assistant_url=https://attacker.example\n"
        "debug=true\n"
        "alexa_speak_error=Oups\n",
        encoding="utf-8",
    )

    strings = skill.load_locale("xx-XX")

    assert strings.keys() == skill.LOCALE_KEYS
    assert strings["alexa_speak_error"] == "Oups"
    assert strings["alexa_speak_help"] == skill.load_locale(skill.DEFAULT_LOCALE)["alexa_speak_help"]
    assert (skill.home_assistant_url, skill.debug) == (HOME_ASSISTANT_URL, False)


def test_locale_strings_are_read_only(skill):
    with pytest.raises(TypeError):
        skill.strings["alexa_speak_error"] = "Oups"


def welcome_messages(skill, locale):
    """The opening phrases of a locale, as spoken by Alexa."""
    return {f"<speak>{phrase.strip()}</speak>" for phrase in skill.load_locale(locale)["alexa_speak_welcome_message"].split(";")}


@pytest.mark.parametrize("locale", ["../outside", "xx-XX/../../outside", "fr_FR", "FR-fr", ""])
def test_request_locale_cannot_select_a_file_outside_the_known_locales(skill, home_assistant, locale_directory, locale):
    (locale_directory.parent / "outside.lang").write_text("alexa_speak_welcome_message=Outside\n", encoding="utf-8")

    response = skill.lambda_handler(alexa_event(launch_request(), locale=locale), lambda_context())

    assert spoken(response) in welcome_messages(skill, skill.DEFAULT_LOCALE)


def test_request_locale_selects_the_matching_strings(skill, home_assistant):
    response = skill.lambda_handler(alexa_event(launch_request(), locale="fr-FR"), lambda_context())

    assert spoken(response) in welcome_messages(skill, "fr-FR")
    assert skill.load_locale("fr-FR") != skill.load_locale(skill.DEFAULT_LOCALE)


LOCALES = sorted(path.stem for path in (Path(__file__).resolve().parents[1] / "lambda_functions" / "locale").glob("*.lang"))


@pytest.mark.parametrize("locale", LOCALES)
def test_phrases_are_valid_speech(skill, locale):
    """Phrases reach Alexa unescaped: no markup in plain phrases, well-formed SSML for the processing message."""
    strings = skill.load_locale(locale)
    for key in sorted(skill.LOCALE_KEYS - {"alexa_speak_processing"}):
        assert not set(strings[key]) & set('<>&"'), (locale, key)
    for phrase in strings["alexa_speak_processing"].split(";"):
        envelope = skill.SPEAK_ENVELOPE.fullmatch(phrase)
        assert envelope and not set(envelope.group(1)) & set('<>&"'), (locale, phrase)
