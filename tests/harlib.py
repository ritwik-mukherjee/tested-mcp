"""Builds HAR entries for tests, in the shape Chrome and Playwright export."""
import json


def entry(method, url, *, status=200, req=None, form=None, resp=None, headers=None,
          cookies=None, mime="application/json", resp_headers=None):
    from urllib.parse import parse_qsl, urlsplit

    request = {
        "method": method,
        "url": url,
        "headers": [{"name": k, "value": v} for k, v in (headers or {}).items()],
        "cookies": [{"name": k, "value": v} for k, v in (cookies or {}).items()],
        "queryString": [{"name": k, "value": v}
                        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True)],
    }
    if req is not None:
        request["postData"] = {"mimeType": "application/json", "text": json.dumps(req)}
    if form is not None:
        request["postData"] = {
            "mimeType": "application/x-www-form-urlencoded",
            "params": [{"name": k, "value": v} for k, v in form.items()],
        }
    content = {"mimeType": mime}
    if resp is not None:
        content["text"] = resp if isinstance(resp, str) else json.dumps(resp)
    return {
        "request": request,
        "response": {
            "status": status,
            "headers": [{"name": k, "value": v} for k, v in (resp_headers or {}).items()],
            "cookies": [],
            "content": content,
        },
    }


def har(*entries):
    return {"log": {"version": "1.2", "entries": list(entries)}}
