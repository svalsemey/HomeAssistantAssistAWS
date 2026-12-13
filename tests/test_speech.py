"""Speech returned by Home Assistant: plain text is escaped, SSML is reduced to the allowed tags."""
import pytest


@pytest.mark.parametrize("text", [
    "S'il vous plaît, où est la clé de l'entrée ?",
    "La fenêtre du salon est ouverte depuis août, c'est sûr.",
    "Le cœur de l’île : « Noël » coûte 12,50 € (environ 13 $).",
    "Привет, мир! Свет включён.",
    "Cześć, żółć! Dobrý deň, čaj.",
    "Die Tür ist geöffnet; draußen sind es 3 °C.",
])
def test_plain_text_keeps_natural_language(skill, text):
    assert skill.improve_response(text) == text


@pytest.mark.parametrize("text, expected", [
    ('Texte <audio src="https://attacker.example/a.mp3"/> suite', 'Texte audio src"https://attacker.example/a.mp3"/ suite'),
    ("R&D </speak><speak>", "R&amp;D /speakspeak"),
    ("a &lt; b", "a &amp;lt; b"),
])
def test_plain_text_cannot_carry_markup(skill, text, expected):
    assert skill.improve_response(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("**Salon** : `22` °C 🌡️", "Salon : 22 °C "),
    ("# Titre\n\n- un\n- deux", " Titre.   un,  deux"),
    ("Dehors, il fait -2° et le porte-clés est là", "Dehors, il fait -2° et le porte clés est là"),
    ("été indien", "été indien"),
    ("नमस्ते 1️⃣", "नमस्ते 1"),
    ("zero​width\x0bcontrol\x00", "zerowidthcontrol-"),
])
def test_plain_text_drops_formatting_symbols(skill, text, expected):
    assert skill.improve_response(text) == expected


def test_german_decimal_separator_is_localized(skill, monkeypatch):
    monkeypatch.setattr(skill, "user_locale", "DE")

    assert skill.improve_response("Es sind 2.4 °C") == "Es sind 2,4 °C"


@pytest.mark.parametrize("ssml, expected", [
    (
        '<speak>Bonjour <break time="300ms"/> <amazon:effect name="whispered">chut &amp; silence</amazon:effect></speak>',
        'Bonjour <break time="300ms"/> <amazon:effect name="whispered">chut &amp; silence</amazon:effect>',
    ),
    (
        "<emphasis level='strong'>fort</emphasis> <say-as interpret-as=\"digits\">123</say-as> sans enveloppe",
        '<emphasis level="strong">fort</emphasis> <say-as interpret-as="digits">123</say-as> sans enveloppe',
    ),
    (
        '<speak><p><s><lang xml:lang="en-US">hello</lang></s></p><voice name="Lea"><w role="amazon:VB">lit</w></voice></speak>',
        '<p><s><lang xml:lang="en-US">hello</lang></s></p><voice name="Lea"><w role="amazon:VB">lit</w></voice>',
    ),
    (
        '<speak><sub alias="deux &lt;2&gt; &quot;guillemets&quot;">2</sub><prosody rate="slow" pitch="low" volume="soft">lent</prosody></speak>',
        '<sub alias=\'deux &lt;2&gt; "guillemets"\'>2</sub><prosody rate="slow" pitch="low" volume="soft">lent</prosody>',
    ),
])
def test_ssml_keeps_the_allowed_tags(skill, ssml, expected):
    assert skill.sanitize_ssml(ssml) == expected


@pytest.mark.parametrize("ssml, expected", [
    ('<speak>Avant <audio src="https://attacker.example/a.mp3"/> après</speak>', "Avant  après"),
    ('<speak><audio src="https://attacker.example/a.mp3">repli</audio></speak>', "repli"),
    ("<speak><speak>imbriqué</speak> <b>gras</b> <mark name='x'/></speak>", "imbriqué gras "),
    ('<speak><x:audio xmlns:x="urn:other" src="https://attacker.example/a.mp3">autre</x:audio></speak>', "autre"),
    ("<speak><![CDATA[<audio src='https://attacker.example/a.mp3'/>]]><!-- note --></speak>", "&lt;audio src='https://attacker.example/a.mp3'/&gt;"),
])
def test_ssml_replaces_other_tags_by_their_content(skill, ssml, expected):
    assert skill.sanitize_ssml(ssml) == expected


def test_ssml_drops_unknown_attributes(skill):
    ssml = '<speak><prosody rate="fast" onclick="x" src="https://attacker.example" xml:lang="fr" amazon:x="1">vite</prosody></speak>'

    assert skill.sanitize_ssml(ssml) == '<prosody rate="fast">vite</prosody>'


@pytest.mark.parametrize("ssml, expected", [
    ("<speak>Ouvert & <break/> non fermé", " Ouvert &amp;   non fermé"),
    ('<!DOCTYPE speak [<!ENTITY bomb "boom">]><speak>&bomb;</speak>', "  &amp;bomb; "),
    ('</ssml><audio src="https://attacker.example/a.mp3"/><ssml>', "   "),
    ("<speak>&nbsp;espace</speak>", " &amp;nbsp;espace "),
])
def test_malformed_ssml_is_spoken_as_plain_text(skill, ssml, expected):
    assert skill.sanitize_ssml(ssml) == expected
