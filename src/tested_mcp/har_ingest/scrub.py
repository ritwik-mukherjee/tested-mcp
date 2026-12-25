"""Reduces a HAR to its API calls, without credentials or email addresses, for sharing.

Names, types and structure are kept, so a scrubbed HAR yields the same spec as the original.
Other personal data (names, addresses) is NOT detected: capture with made-up data.
"""
import base64
import copy
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .parser import is_api_call
from .secrets import RANDOM, is_sensitive

REDACTED = "REDACTED"
_EMAIL = re.compile(r"[\w.+-]+(@|%40)[\w-]+(\.[\w-]+)+")


def _mask(text: str) -> str:
    return RANDOM.sub(REDACTED, _EMAIL.sub(lambda m: f"user{m[1]}example.com", text))


def _clean(value: Any, secret: bool = False) -> Any:
    if isinstance(value, dict):
        return {k: _clean(v, secret or is_sensitive(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v, secret) for v in value]
    if isinstance(value, str):
        return REDACTED if secret else _mask(value)
    if secret and isinstance(value, (int, float)) and not isinstance(value, bool):
        return type(value)(0)
    return value


def _clean_pairs(pairs: list[dict], always: bool = False) -> None:
    for pair in pairs:
        if "value" in pair:
            pair["value"] = _clean(pair["value"], always or is_sensitive(pair["name"]))


def _clean_query(query: str) -> str:
    return urlencode([(k, _clean(v, is_sensitive(k)))
                      for k, v in parse_qsl(query, keep_blank_values=True)])


def _clean_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=_mask(parts.path), query=_clean_query(parts.query), fragment=""))


def _clean_json_text(text: str) -> str:
    try:
        return json.dumps(_clean(json.loads(text)))
    except ValueError:
        return ""  # Can't tell what is in it, so keep none of it.


def scrub_har(har: dict) -> dict:
    har = {"log": {**har["log"], "pages": [],
                   "entries": copy.deepcopy([e for e in har["log"]["entries"] if is_api_call(e)])}}
    for entry in har["log"]["entries"]:
        request, response = entry["request"], entry["response"]
        request["url"] = _clean_url(request["url"])
        _clean_pairs(request.get("queryString", []))
        for message in (request, response):
            _clean_pairs(message.get("cookies", []), always=True)
            for header in message.get("headers", []):
                if header["name"].lower() in ("referer", "location"):
                    header["value"] = _clean_url(header["value"])
            _clean_pairs(message.get("headers", []))
        if response.get("redirectURL"):
            response["redirectURL"] = _clean_url(response["redirectURL"])

        if post := request.get("postData"):
            _clean_pairs(post.get("params", []))
            if "text" in post:
                is_form = "x-www-form-urlencoded" in post.get("mimeType", "")
                post["text"] = (_clean_query if is_form else _clean_json_text)(post["text"])

        content = response.get("content", {})
        if content.get("text"):
            text = content["text"]
            if content.pop("encoding", None) == "base64":
                text = base64.b64decode(text).decode("utf-8", "replace")
            content["text"] = _clean_json_text(text)
        for key in [k for k in entry if k.startswith("_")]:
            del entry[key]  # Vendor extras, such as Chrome's _initiator and websocket messages.
    return har
