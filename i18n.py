"""Interface translations.

Spanish is the source language: every message is written in Spanish in the code and
``translations/<lang>.json`` maps it to the other languages. A missing translation
falls back to Spanish. Catalog data (titles, synopses, IPTV categories) is not translated.

Mark messages with ``_("...")`` (translated now) or ``N_("...")`` (constant translated
later with ``_(value)``) in Python and templates, and with ``tr("...")`` in static/*.js.
Placeholders use ``{name}``. ``tests/test_i18n.py`` checks that every marked message
has an English and a French translation.
"""

import ast
import hashlib
import json
import re
from pathlib import Path

from flask import has_request_context, request

ROOT = Path(__file__).resolve().parent
DEFAULT_LANGUAGE = "es"
LANGUAGES = {"es": "Español", "en": "English", "fr": "Français"}
COOKIE = "lang"
DATE_FORMATS = {"es": "%d/%m/%Y", "fr": "%d/%m/%Y", "en": "%Y-%m-%d"}


def N_(text):
    return text


def _load(language):
    path = ROOT / "translations" / f"{language}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


TRANSLATIONS = {language: _load(language) for language in LANGUAGES if language != DEFAULT_LANGUAGE}


def current_language():
    if not has_request_context():
        return DEFAULT_LANGUAGE
    language = request.cookies.get(COOKIE, DEFAULT_LANGUAGE)
    return language if language in LANGUAGES else DEFAULT_LANGUAGE


def gettext(text, language=None, **values):
    language = language or current_language()
    translated = TRANSLATIONS.get(language, {}).get(text) or text
    return translated.format(**values) if values else translated


_ = gettext


class Message(str):
    """Spanish text that keeps its template and values, so that it can be translated where it is shown.

    Background jobs (sync, TMDB batch, AI index) have no request, so no language: they keep the
    Spanish text and the endpoint that returns it to the browser translates it with translated()."""

    def __new__(cls, template, **values):
        message = super().__new__(cls, template.format(**values) if values else template)
        message.template, message.values = template, values
        return message


def translated(text):
    """Text marked with N_() or a Message, in the language of the current request."""
    if isinstance(text, Message):
        return _(text.template, **{key: translated(value) if isinstance(value, Message) else value
                                   for key, value in text.values.items()})
    return _(text) if isinstance(text, str) else text


def error_message(error):
    """An exception's message, keeping its Message (str() would drop the template)."""
    if len(error.args) == 1 and isinstance(error.args[0], str):
        return error.args[0]
    return str(error)


def date_format():
    return DATE_FORMATS[current_language()]


_TEMPLATE_CALL = re.compile(r"""\b_\(\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
_JS_CALL = re.compile(r'''\btr\(\s*("(?:[^"\\]|\\.)*")''')


def python_messages(root=ROOT):
    messages = set()
    for path in sorted(root.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"_", "N_"}
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                messages.add(node.args[0].value)
    return messages


def template_messages(root=ROOT):
    return {
        ast.literal_eval(match.group(1))
        for path in sorted((root / "templates").glob("*.html"))
        for match in _TEMPLATE_CALL.finditer(path.read_text(encoding="utf-8"))
    }


def js_messages(root=ROOT):
    return {
        json.loads(match.group(1))
        for path in sorted((root / "static").glob("*.js"))
        for match in _JS_CALL.finditer(path.read_text(encoding="utf-8"))
    }


def all_messages(root=ROOT):
    return python_messages(root) | template_messages(root) | js_messages(root)


_JS_KEYS = sorted(js_messages())


def js_catalog(language):
    translations = TRANSLATIONS.get(language, {})
    return {key: translations[key] for key in _JS_KEYS if translations.get(key)}


def js_version(language):
    payload = json.dumps(js_catalog(language), ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()[:12]
