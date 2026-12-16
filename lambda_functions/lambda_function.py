# -*- coding: utf-8 -*-
import warnings
import sys

if not sys.warnoptions:
    warnings.filterwarnings("ignore", category=SyntaxWarning)

import os
import re
import logging
import json
import random
import asyncio
import functools
import unicodedata
import uuid
import requests
import requests.exceptions
import ask_sdk_core.utils as ask_utils

from ask_sdk_core.skill_builder import CustomSkillBuilder
from ask_sdk_core.api_client import DefaultApiClient
from ask_sdk_core.dispatch_components import AbstractRequestHandler, AbstractExceptionHandler
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_model import Response
from ask_sdk_model.interfaces.alexa.presentation.apl import RenderDocumentDirective, ExecuteCommandsDirective, OpenUrlCommand
from ask_sdk_model.services.directive import (
    SendDirectiveRequest, Header, SpeakDirective
)
from ask_sdk_model.ui import LinkAccountCard
from collections.abc import Mapping
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

BASE_DIR = Path(__file__).resolve().parent
LOCALE_DIR = BASE_DIR / "locale"
DEFAULT_LOCALE = "en-US"
LOCALE_NAME = re.compile(r"[a-z]{2}-[A-Z]{2}")
# Locale files are plain data: these are the only keys read from them
LOCALE_KEYS = frozenset({
    "alexa_speak_error",
    "alexa_speak_exit",
    "alexa_speak_help",
    "alexa_speak_next_message",
    "alexa_speak_open_dashboard",
    "alexa_speak_processing",
    "alexa_speak_question",
    "alexa_speak_timeout",
    "alexa_speak_welcome_message",
    "echo_screen_button_text",
    "echo_screen_click_text",
    "echo_screen_welcome_text",
    "keywords_to_close_skill",
    "keywords_to_open_dashboard",
})

# Characters kept in plain-text speech besides the letters, digits and spaces of any script
SPEAKABLE_CHARACTERS = frozenset(".,;:!?'’\"«»()%°€$£+-/&\t\n\r")
# SSML tags relayed to Alexa, each with the attributes kept on it: the tags Alexa supports,
# except <audio> (plays remote content) and <speak> (added by the SDK)
SSML_TAGS = MappingProxyType({
    "amazon:domain": ("name",),
    "amazon:effect": ("name",),
    "amazon:emotion": ("name", "intensity"),
    "break": ("strength", "time"),
    "emphasis": ("level",),
    "lang": ("xml:lang",),
    "p": (),
    "phoneme": ("alphabet", "ph"),
    "prosody": ("rate", "pitch", "volume"),
    "s": (),
    "say-as": ("interpret-as", "format"),
    "sub": ("alias",),
    "voice": ("name",),
    "w": ("role",),
})
SSML_MARKUP = re.compile(r"<[^>]*>")
# Private URI the "amazon:" prefix is bound to while parsing; it never reaches the output
AMAZON_NAMESPACE = "urn:alexa:ssml:amazon"
SSML_PREFIXES = MappingProxyType({AMAZON_NAMESPACE: "amazon", "http://www.w3.org/XML/1998/namespace": "xml"})
# Amazon Polly voice names are case-sensitive and made of unaccented letters only (Celine, Lea, Mathieu)
VOICE_NAME = re.compile(r"[A-Za-z]+")
# Tags Alexa cannot apply to an Amazon Polly voice, replaced by their content when the skill speaks with one;
# a nested <voice> would switch to another voice
VOICE_INCOMPATIBLE_TAGS = frozenset({"amazon:domain", "amazon:emotion", "emphasis", "voice"})
# Envelope the Alexa Skills Kit SDK puts around every speech
SPEAK_ENVELOPE = re.compile(r"<speak>(.*)</speak>", re.DOTALL)

ENTITY_ID = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
# Seconds kept to build the Alexa response once Home Assistant has replied
RESPONSE_MARGIN = 1.0
# Time granted to a Home Assistant call when the Lambda context reports no deadline
DEFAULT_TIMEOUT = 10.0


def env_flag(name: str) -> bool:
    """Read a boolean environment variable: only "true", in any letter case, enables it."""
    return os.environ.get(name, "").strip().lower() == "true"


# Log configuration
debug = env_flag('debug')
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG if debug else logging.INFO)


def load_home_assistant_url() -> str:
    """Return the Home Assistant base URL, or an empty string unless it is a plain https:// URL."""
    url = os.environ.get('home_assistant_url', "").strip().rstrip("/")
    try:
        parts = urlsplit(url)
        is_valid = parts.scheme == "https" and bool(parts.hostname) and not (
            parts.username or parts.password or parts.query or parts.fragment
        )
    except ValueError:
        is_valid = False
    if url and not is_valid:
        logger.error("Ignoring 'home_assistant_url': an https:// URL without credentials, query or fragment is required.")
    return url if is_valid else ""


def load_assist_input_entity() -> str:
    """Return the entity holding the conversation starter prompt, or an empty string if it is not an entity ID."""
    entity = os.environ.get('assist_input_entity', "input_text.assistant_input").strip()
    if ENTITY_ID.fullmatch(entity):
        return entity
    logger.error("Ignoring 'assist_input_entity': an entity ID such as input_text.assistant_input is required.")
    return ""


def with_voice(ssml: str) -> str:
    """Return SSML spoken by the configured Amazon Polly voice; empty speech is left unchanged."""
    envelope = SPEAK_ENVELOPE.fullmatch(ssml) if alexa_voice else None
    if not (envelope and envelope.group(1).strip()):
        return ssml
    return f"<speak><voice name={quoteattr(alexa_voice)}>{envelope.group(1)}</voice></speak>"


def load_alexa_voice() -> str:
    """Return the Amazon Polly voice the skill speaks with, or an empty string for Alexa's own voice."""
    voice = os.environ.get('alexa_voice', "").strip()
    if voice and not VOICE_NAME.fullmatch(voice):
        logger.error("Ignoring 'alexa_voice': an Amazon Polly voice name without accents, such as Mathieu, is required.")
        return ""
    return voice


def read_locale_file(locale: str) -> dict[str, str]:
    """Read the known keys of a locale file; any other key is reported and ignored."""
    entries = {}
    try:
        with (LOCALE_DIR / f"{locale}.lang").open(encoding='utf-8') as f:
            for line in f:
                name, separator, value = line.strip().partition('=')
                if not separator:
                    continue
                if name in LOCALE_KEYS:
                    entries[name] = value
                else:
                    logger.warning("Ignoring unknown key %r in locale %s", name, locale)
    except (OSError, UnicodeError) as e:
        logger.error("Error loading locale %s: %s", locale, e)
    return entries


@functools.lru_cache(maxsize=None)
def load_locale(locale: str) -> Mapping[str, str]:
    """Return the read-only strings of a locale, completed with the default locale for missing keys."""
    fallback = dict.fromkeys(LOCALE_KEYS, "") if locale == DEFAULT_LOCALE else load_locale(DEFAULT_LOCALE)
    return MappingProxyType({**fallback, **read_locale_file(locale)})


# Thread pool max workers
executor = ThreadPoolExecutor(max_workers=5)
# Environment variables are read once; boolean flags are enabled by the value "true" only
home_assistant_url = load_home_assistant_url()
apl_document_token = str(uuid.uuid4())
assist_input_entity = load_assist_input_entity()
alexa_voice = load_alexa_voice()
home_assistant_agent_id = os.environ.get('home_assistant_agent_id', None)
home_assistant_language = os.environ.get('home_assistant_language', None)
home_assistant_room_recognition = env_flag('home_assistant_room_recognition')
home_assistant_kioskmode = env_flag('home_assistant_kioskmode')
ask_for_further_commands = env_flag('ask_for_further_commands')
suppress_greeting = env_flag('suppress_greeting')
enable_acknowledgment_sound = env_flag('enable_acknowledgment_sound')
# State of the request being handled (a Lambda instance serves one request at a time);
# access tokens and conversation IDs are never kept here
strings = load_locale(DEFAULT_LOCALE)
user_locale = "US"  # Default locale
last_interaction_date = None
is_apl_supported = False


def localized_items(key: str) -> list[str]:
    """Return the non-empty alternatives of a semicolon-separated locale string."""
    return [item for item in map(str.strip, strings[key].split(";")) if item]


def pick_random_phrase(key: str) -> str:
    """Pick a random phrase from a semicolon-separated locale string."""
    return random.choice(localized_items(key) or [""])


def ha_headers(token: str) -> dict[str, str]:
    """Build the headers of a Home Assistant API call made on behalf of the linked user."""
    return {
        "Authorization": "Bearer {}".format(token),
        "Content-Type": "application/json",
    }


def conversation_timeout(handler_input: HandlerInput) -> float:
    """Return the time Home Assistant has to reply, derived from the remaining Lambda execution time."""
    try:
        return max(handler_input.context.get_remaining_time_in_millis() / 1000 - RESPONSE_MARGIN, RESPONSE_MARGIN)
    except AttributeError:
        return DEFAULT_TIMEOUT


def unlinked_account_response(handler_input: HandlerInput) -> Response:
    """Answer a request that carries no Home Assistant access token."""
    logger.error("No access token in the request: link the skill to Home Assistant in the Alexa app.")
    return handler_input.response_builder.speak(pick_random_phrase("alexa_speak_error")).set_card(LinkAccountCard()).response


# Helper: fetch text input via webhook
def fetch_prompt_from_ha(token: str) -> str:
    """
    Reads the state of your input_text helper directly via REST API.
    """
    if not (home_assistant_url and assist_input_entity):
        return ""
    try:
        url = f"{home_assistant_url}/api/states/{assist_input_entity}"
        resp = requests.get(url, headers=ha_headers(token), timeout=5, allow_redirects=False)
        if resp.status_code == 200:
            return resp.json().get("state", "").strip()
        else:
            logger.error("HA state fetch failed: HTTP %s", resp.status_code)
            logger.debug("HA state fetch response: %s", resp.text)
    except Exception as e:
        logger.error(f"Error fetching prompt from HA state: {e}")
    return ""

def localize(handler_input):
    """Select the strings of the request locale, falling back to the default locale."""
    global strings, user_locale

    locale = handler_input.request_envelope.request.locale or DEFAULT_LOCALE
    is_available = LOCALE_NAME.fullmatch(locale) and (LOCALE_DIR / f"{locale}.lang").is_file()
    strings = load_locale(locale if is_available else DEFAULT_LOCALE)

    # save user_locale var for regional differences in number handling like 2.4°C / 2,4°C
    user_locale = locale.rpartition("-")[2]  # "de-DE" -> "DE" split to respect lang differencies (not country specific)

class LaunchRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input):
        global last_interaction_date, is_apl_supported
        
        localize(handler_input)

        # Obtaining Account Linking token
        token = handler_input.request_envelope.context.system.user.access_token
        if not token:
            return unlinked_account_response(handler_input)

        # Check for a pre-set prompt from HA
        prompt = fetch_prompt_from_ha(token)
        # Only treat valid prompts that are not the literal "none"
        if prompt and prompt.lower() != "none":
            # Process this prompt as user input and keep session open for follow-up
            response = process_conversation(
                prompt, token, handler_input.attributes_manager.session_attributes, conversation_timeout(handler_input)
            )
            return handler_input.response_builder.speak(response).ask(pick_random_phrase("alexa_speak_question")).response

        # No prompt and Checks if the device has a screen (APL support), if so, loads the interface
        device = handler_input.request_envelope.context.system.device
        is_apl_supported = device.supported_interfaces.alexa_presentation_apl is not None
        logger.debug("Device: " + repr(device))
        
        # Renders the APL document with the button to open HA (if the device has a screen)
        if is_apl_supported:
            handler_input.response_builder.add_directive(
                RenderDocumentDirective(token=apl_document_token, document=load_template("apl_openha.json"))
            )
            
        # Sets the last access and defines which welcome phrase to respond to
        now = datetime.now(timezone(timedelta(hours=-3)))
        current_date = now.strftime('%Y-%m-%d')
        speak_output = pick_random_phrase("alexa_speak_next_message")
        if last_interaction_date != current_date:
            # First run of the day
            speak_output = pick_random_phrase("alexa_speak_welcome_message")
            last_interaction_date = current_date

        if suppress_greeting:
            return handler_input.response_builder.ask("").response
        else:
            return handler_input.response_builder.speak(speak_output).ask(speak_output).response

# Helper function to send progressive response with acknowledgment sound
def send_acknowledgment_sound(handler_input, request):
    """
    Sends a progressive response with an acknowledgment sound to inform the user
    that their request is being processed.
    
    Args:
        handler_input: The handler input from Alexa
        request: The request object containing request_id
        
    Returns:
        bool: True if sound was sent successfully, False otherwise
    """
    if not request.request_id:
        logger.warning("Cannot send acknowledgment sound: missing request_id")
        return False
        
    processing_msg = pick_random_phrase("alexa_speak_processing")
    if not processing_msg:
        logger.warning("Cannot send acknowledgment sound: missing alexa_speak_processing")
        return False
    
    try:
        # Send progressive response with acknowledgment sound
        directive_header = Header(request_id=request.request_id)
        speak_directive = SpeakDirective(speech=with_voice(processing_msg))
        directive_request = SendDirectiveRequest(
            header=directive_header, directive=speak_directive
        )
        
        directive_service_client = handler_input.service_client_factory.get_directive_service()
        directive_service_client.enqueue(directive_request)
        logger.debug("Acknowledgment sound sent via progressive response")
        return True
    except Exception as e:
        logger.warning(f"Failed to send acknowledgment sound: {e}")
        return False

# Execute the asynchronous part with asyncio
def run_async_in_executor(func, *args):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(loop.run_in_executor(executor, func, *args))
    finally:
        loop.close()

class GptQueryIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("GptQueryIntent")(handler_input)

    def handle(self, handler_input):
        # Ensure locale is set correctly
        localize(handler_input)

        request = handler_input.request_envelope.request
        context = handler_input.request_envelope.context
        response_builder = handler_input.response_builder

        # Get the account linking token
        token = context.system.user.access_token
        if not token:
            return unlinked_account_response(handler_input)

        # Extract user query (logged in debug mode only: it is what the user said)
        query = request.intent.slots["query"].value
        logger.debug("Query received from Alexa: %r", query)

        # Handle keyword-based logic
        keyword_response = keywords_exec(query, handler_input)
        if keyword_response:
            return keyword_response

        # Include device ID if needed
        device_id = ""
        if home_assistant_room_recognition:
            device_id = f". device_id: {context.system.device.device_id}"

        # Send acknowledgment sound if enabled (using progressive response)
        if enable_acknowledgment_sound:
            send_acknowledgment_sound(handler_input, request)

        # Run async call
        full_query = query + device_id
        response = run_async_in_executor(
            process_conversation,
            full_query,
            token,
            handler_input.attributes_manager.session_attributes,
            conversation_timeout(handler_input),
        )

        logger.debug(f"Ask for further commands enabled: {ask_for_further_commands}")
        if ask_for_further_commands:
            return response_builder.speak(response).ask(pick_random_phrase("alexa_speak_question")).response
        else:
            return response_builder.speak(response).set_should_end_session(True).response

# Handles keywords to execute specific commands
def keywords_exec(query, handler_input):
    # Commands to open the dashboard
    keywords_top_open_dash = localized_items("keywords_to_open_dashboard")
    if any(ko.lower() in query.lower() for ko in keywords_top_open_dash):
        logger.info("Opening Home Assistant dashboard")
        open_page(handler_input)
        return handler_input.response_builder.speak(strings["alexa_speak_open_dashboard"]).response

    # Commands to close the skill — only if query has 3 or fewer words and matches closing keywords exactly
    keywords_close_skill = [k.lower() for k in localized_items("keywords_to_close_skill")]
    query_words = query.lower().split()
    if len(query_words) <= 3:
        for kc in keywords_close_skill:
            # Match whole word or phrase using word boundaries to avoid substrings
            if re.search(r'\b' + re.escape(kc) + r'\b', query.lower()):
                logger.info("Closing skill from keyword command")
                return CancelOrStopIntentHandler().handle(handler_input)

    # If it is not a keyword or the context does not allow closing
    return None


# Calls the Home Assistant API and handles the response
def process_conversation(query: str, token: str, session_attributes: dict, timeout: float) -> str:
    """
    Send a sentence to the Home Assistant conversation API and return the reply as speech that is safe to embed in SSML.
    
    Args:
        query: The sentence to process
        token: The Home Assistant access token received with the Alexa request
        session_attributes: The Alexa session attributes, where the conversation ID is kept between turns
        timeout: The number of seconds Home Assistant has to reply
    """
    # Gets user-configured environment variables
    if not home_assistant_url:
        logger.error("Please set the 'home_assistant_url' AWS Lambda Functions environment variable to an https:// URL.")
        return pick_random_phrase("alexa_speak_error")
        
    try:
        data = {
            "text": replace_words(query)
        }
        # Adding optional parameters to request
        if home_assistant_language:
            data["language"] = home_assistant_language
        if home_assistant_agent_id:
            data["agent_id"] = home_assistant_agent_id
        if session_attributes.get("conversation_id"):
            data["conversation_id"] = session_attributes["conversation_id"]

        ha_api_url = "{}/api/conversation/process".format(home_assistant_url)
        logger.debug(f"HA request url: {ha_api_url}")        
        logger.debug(f"HA request data: {data}")
        
        # Redirects are refused: the access token only ever goes to the configured URL
        response = requests.post(ha_api_url, headers=ha_headers(token), json=data, timeout=timeout, allow_redirects=False)
        
        logger.debug(f"HA response status: {response.status_code}")
        logger.debug(f"HA response data: {response.text}")
        
        contenttype = response.headers.get('Content-Type', '').partition(';')[0].strip().lower()
        logger.debug(f"Content-Type: {contenttype}")
        
        if (contenttype == "application/json"):
            response_data = response.json()
            speech = None

            if response.status_code == 200 and "response" in response_data:
                if response_data.get("conversation_id"):
                    session_attributes["conversation_id"] = response_data["conversation_id"]
                response_type = response_data["response"]["response_type"]
                
                if response_type == "action_done" or response_type == "query_answer":
                    # Extract speech, preferring SSML over plain text
                    speech, is_ssml = extract_speech(response_data["response"]["speech"])
                    
                    if speech and "device_id:" in speech:
                        speech = speech.split("device_id:")[0].strip()
                elif response_type == "error":
                    # Extract speech, preferring SSML over plain text
                    speech, is_ssml = extract_speech(response_data["response"]["speech"])
                    logger.error(f"Error code: {response_data['response']['data']['code']}")
                else:
                    speech = pick_random_phrase("alexa_speak_error")
                    is_ssml = False

            if not speech:
                if "message" in response_data:
                    message = response_data["message"]
                    logger.error(f"Empty speech: {message}")
                    return improve_response(f"{strings['alexa_speak_error']} {message}")
                else:
                    logger.error("Empty speech: HTTP %s", response.status_code)
                    return pick_random_phrase("alexa_speak_error")

            # SSML is reduced to the allowed tags; plain text is cleaned up and escaped
            if is_ssml:
                logger.debug("Returning SSML response")
                return sanitize_ssml(speech)
            else:
                logger.debug("Returning plain text response with improvements")
                return improve_response(speech)
        else:
            # The body is only available in the debug log above: it may quote what was said
            logger.error("Error processing request: HTTP %s with content type %r", response.status_code, contenttype)
            return pick_random_phrase("alexa_speak_error")
            
    except requests.exceptions.Timeout as te:
        logger.error(f"Timeout when communicating with Home Assistant: {str(te)}", exc_info=True)
        return strings["alexa_speak_timeout"]

    except Exception as e:
        logger.error(f"Error processing response: {str(e)}", exc_info=True)
        return pick_random_phrase("alexa_speak_error")

# Extract speech from Home Assistant response, preferring SSML over plain text
def extract_speech(speech_data):
    """
    Extract speech from HA response data, preferring SSML when available.
    
    Args:
        speech_data: Dictionary containing speech data from HA response
        
    Returns:
        Tuple of (speech_text, is_ssml)
    """
    # Check for SSML first
    if "ssml" in speech_data and speech_data["ssml"].get("speech"):
        speech = speech_data["ssml"]["speech"]
        logger.debug(f"Using SSML response: {speech}")
        return speech, True
    
    # Fall back to plain text
    if "plain" in speech_data and speech_data["plain"].get("speech"):
        speech = speech_data["plain"]["speech"]
        logger.debug(f"Using plain text response: {speech}")
        return speech, False
    
    # No speech found
    return None, False

# Replaces incorrectly generated words by Alexa interpreter in the query
def replace_words(query):
    query = query.replace('4.º','quarto')
    return query

def keep_speakable(text: str) -> str:
    """
    Reduce a text to what plain-text speech keeps: the letters and digits of any script,
    the combining marks attached to a letter, spaces and common punctuation.
    """
    kept = []
    for char in unicodedata.normalize("NFC", text):
        category = unicodedata.category(char)
        if category[0] in "LN" or category == "Zs" or char in SPEAKABLE_CHARACTERS:
            kept.append(char)
        elif category[0] == "M" and kept and unicodedata.category(kept[-1])[0] in "LM":
            kept.append(char)
    return "".join(kept)

# Replaces words and special characters to improve API response speech
def improve_response(speech):
    speech = speech.replace(':\n\n', '').replace('\n\n', '. ').replace('\n', ',').replace('_', ' ')
    # Keep a minus sign ("-2°"); any other hyphen/dash (bullets, "well-known") becomes a space
    speech = re.sub(r'(?<![\w])-(?=\d)', '\x00', speech).replace('-', ' ').replace('\x00', '-')

    # Change decimal separator if user_locale = "de-DE"
    if user_locale == "DE":
        # Only replace decimal separators and not 1.000 separators
        speech = re.sub(r'(\d+)\.(\d{1,3})(?!\d)', r'\1,\2', speech)  # Decimal point (e.g. 2.4 -> 2,4)
    
    # Drop formatting symbols and emoji, then escape the rest so that none of it can be read as SSML
    return escape(keep_speakable(speech))

def ssml_name(name: str) -> str | None:
    """Convert a parsed XML name ("local" or "{namespace}local") to its SSML form; None for an unknown namespace."""
    if not name.startswith("{"):
        return name
    namespace, _, local = name[1:].partition("}")
    return f"{SSML_PREFIXES[namespace]}:{local}" if namespace in SSML_PREFIXES else None

def kept_attributes(name: str | None, element: ElementTree.Element) -> dict[str, str] | None:
    """Return the attributes kept on an SSML tag, or None when the tag must be replaced by its content."""
    if name not in SSML_TAGS or (alexa_voice and name in VOICE_INCOMPATIBLE_TAGS):
        return None
    attributes = {
        attribute: value
        for attribute, value in ((ssml_name(key), value) for key, value in element.attrib.items())
        if attribute in SSML_TAGS[name]
    }
    if alexa_voice:
        # Speechcons and pitch changes only work with Alexa's own voice
        if name == "say-as" and attributes.get("interpret-as") == "interjection":
            return None
        attributes.pop("pitch", None)
    return attributes

def render_ssml(element: ElementTree.Element) -> str:
    """
    Serialize the content of a parsed SSML element.

    Allowed tags are kept with their allowed attributes; any other tag is replaced by its content.
    """
    parts = [escape(element.text or "")]
    for child in element:
        name, content = ssml_name(child.tag), render_ssml(child)
        attributes = kept_attributes(name, child)
        if attributes is not None:
            markup = "".join(f" {attribute}={quoteattr(value)}" for attribute, value in attributes.items())
            content = f"<{name}{markup}>{content}</{name}>" if content else f"<{name}{markup}/>"
        parts.append(content + escape(child.tail or ""))
    return "".join(parts)

# Reduces SSML received from Home Assistant to the tags allowed in SSML_TAGS
def sanitize_ssml(ssml: str) -> str:
    """
    Return SSML limited to the allowed tags, without its <speak> envelope.

    Markup that is not well-formed is removed and the text is spoken as plain text.
    """
    try:
        # The enclosing element binds the "amazon:" prefix and makes any DOCTYPE or entity
        # declaration a syntax error, which rules out entity expansion
        return render_ssml(ElementTree.fromstring(f'<ssml xmlns:amazon="{AMAZON_NAMESPACE}">{ssml}</ssml>'))
    except ElementTree.ParseError as e:
        logger.warning("Malformed SSML received from Home Assistant, spoken as plain text: %s", e)
        return improve_response(SSML_MARKUP.sub(" ", ssml))

# Loads the initial APL screen template
def load_template(filename):
    with (BASE_DIR / filename).open(encoding='utf-8') as f:
        template = json.load(f)

    if filename == 'apl_openha.json':
        # Locate dynamic texts in the APL
        template['mainTemplate']['items'][0]['items'][0]['text'] = strings["echo_screen_welcome_text"]
        template['mainTemplate']['items'][0]['items'][1]['text'] = strings["echo_screen_click_text"]
        template['mainTemplate']['items'][0]['items'][2]['onPress']['source'] = get_hadash_url()
        template['mainTemplate']['items'][0]['items'][2]['item']['text'] = strings["echo_screen_button_text"]

    return template

# Opens Home Assistant dashboard in Silk browser
def open_page(handler_input):
    if is_apl_supported:
        # Renders an empty template, required for the OpenURL command
        # https://amazon.developer.forums.answerhub.com/questions/220506/alexa-open-a-browser.html
        
        handler_input.response_builder.add_directive(
            RenderDocumentDirective(
                token=apl_document_token,
                document=load_template("apl_empty.json")
            )
        )
        
        # Open default page of dashboard
        handler_input.response_builder.add_directive(
            ExecuteCommandsDirective(
                token=apl_document_token,
                commands=[OpenUrlCommand(source=get_hadash_url())]
            )
        )

# Builds the Home Assistant dashboard URL
def get_hadash_url():
    ha_dashboard_url = home_assistant_url
    ha_dashboard_url += "/{}".format(os.environ.get("home_assistant_dashboard", "lovelace"))
    
    
    if home_assistant_kioskmode:
        ha_dashboard_url += '?kiosk'
    
    logger.debug(f"ha_dashboard_url: {ha_dashboard_url}")
    return ha_dashboard_url

class HelpIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input):
        speak_output = pick_random_phrase("alexa_speak_help")
        return handler_input.response_builder.speak(speak_output).ask(speak_output).response

class CancelOrStopIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_intent_name("AMAZON.CancelIntent")(handler_input) or ask_utils.is_intent_name("AMAZON.StopIntent")(handler_input)

    def handle(self, handler_input):
        speak_output = pick_random_phrase("alexa_speak_exit")
        return handler_input.response_builder.speak(speak_output).set_should_end_session(True).response

class SessionEndedRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input):
        return handler_input.response_builder.response

class CanFulfillIntentRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input):
        return ask_utils.is_request_type("CanFulfillIntentRequest")(handler_input)

    def handle(self, handler_input):
        localize(handler_input)
        
        intent_name = handler_input.request_envelope.request.intent.name if handler_input.request_envelope.request.intent else None
        if intent_name == "GptQueryIntent":
            return handler_input.response_builder.can_fulfill("YES").add_can_fulfill_intent("YES").response
        else:
            return handler_input.response_builder.can_fulfill("NO").add_can_fulfill_intent("NO").response

class CatchAllExceptionHandler(AbstractExceptionHandler):
    def can_handle(self, handler_input, exception):
        return True

    def handle(self, handler_input, exception):
        logger.error(exception, exc_info=True)
        speak_output = pick_random_phrase("alexa_speak_error")
        return handler_input.response_builder.speak(speak_output).ask(speak_output).response

sb = CustomSkillBuilder(api_client=DefaultApiClient())
# When the 'skill_id' environment variable is set, requests addressed to any other skill are rejected
sb.skill_id = os.environ.get('skill_id', "").strip() or None
sb.add_request_handler(LaunchRequestHandler())
sb.add_request_handler(GptQueryIntentHandler())
sb.add_request_handler(HelpIntentHandler())
sb.add_request_handler(CancelOrStopIntentHandler())
sb.add_request_handler(SessionEndedRequestHandler())
sb.add_request_handler(CanFulfillIntentRequestHandler())
sb.add_exception_handler(CatchAllExceptionHandler())
skill_handler = sb.lambda_handler()


def apply_voice(response: dict) -> None:
    """Have every speech of a serialized response, reprompt included, spoken by the configured voice."""
    for speech in (response.get("outputSpeech"), (response.get("reprompt") or {}).get("outputSpeech")):
        if speech and speech.get("type") == "SSML":
            speech["ssml"] = with_voice(speech.get("ssml", ""))


def lambda_handler(event, context):
    """Entry point of the Lambda function; responses built by error handlers get the voice too."""
    envelope = skill_handler(event, context)
    if alexa_voice and envelope:
        apply_voice(envelope.get("response") or {})
    return envelope