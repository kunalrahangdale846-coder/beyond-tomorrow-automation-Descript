"""Safe diagnostics for the Beyond Tomorrow Canva OAuth Worker.

This script never prints secret values, OAuth state, authorization codes, tokens,
or Worker source. It reports endpoint status and redacted route metadata only.
"""
from __future__ import annotations

import json
import os
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, parse_qsl
from urllib.request import Request, build_opener, HTTPRedirectHandler


SECRET_NAMES = (
    "CANVA_CLIENT_ID",
    "CANVA_CLIENT_SECRET",
    "CANVA_WORKER_SHARED_SECRET",
    "CANVA_WORKER_URL",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
)


class RouteParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.routes = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        for key in ("href", "action"):
            value = values.get(key, "")
            if value.startswith("/") and not value.startswith("//"):
                self.routes.add(value.split("?", 1)[0][:200])


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def requested_scope_names(location: str) -> list[str]:
    """Return only OAuth scope labels from a redirect URL, never secret query values."""
    values = dict(parse_qsl(urlsplit(location).query, keep_blank_values=True))
    return sorted(set(values.get("scope", "").split()))


def sanitize_location(value: str) -> dict:
    parsed = urlsplit(value)
    return {
        "host": parsed.netloc[:180],
        "path": parsed.path[:240],
        "query_parameter_names": sorted({key for key, _ in parse_qsl(parsed.query, keep_blank_values=True)})[:30],
    }


def request(url: str, headers: dict[str, str], timeout: int = 8, follow: bool = True):
    opener = build_opener() if follow else build_opener(NoRedirect)
    req = Request(url, headers=headers, method="GET")
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read(20000)
            return response.status, response.headers.get("Content-Type", ""), body, response.headers
    except HTTPError as exc:
        body = exc.read(20000)
        return exc.code, exc.headers.get("Content-Type", ""), body, exc.headers
    except (URLError, TimeoutError, OSError) as exc:
        return None, "", b"", {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}


def main():
    report = {
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "canva_secret_names_present": [name for name in SECRET_NAMES[:4] if os.environ.get(name, "").strip()],
        "missing_canva_secret_names": [name for name in SECRET_NAMES[:4] if not os.environ.get(name, "").strip()],
        "worker": {"probes": [], "routes_discovered_from_root": []},
        "cloudflare_workers_api": {"status": "not_attempted", "worker_script_names": []},
        "next_step": "Inspect this report; it contains no secret values.",
    }
    base = os.environ.get("CANVA_WORKER_URL", "").strip().rstrip("/")
    shared = os.environ.get("CANVA_WORKER_SHARED_SECRET", "").strip()
    if base:
        parsed = urlsplit(base)
        report["worker"]["configured_url_host"] = parsed.netloc[:180]
        if parsed.scheme != "https" or not parsed.netloc:
            report["worker"]["url_validation"] = "invalid_https_url"
        else:
            report["worker"]["url_validation"] = "valid_https_url"
            headers = {"Accept": "application/json,text/html", "User-Agent": "BeyondTomorrow-Canva-Probe/1.0"}
            if shared:
                headers.update({
                    "Authorization": "Bearer " + shared,
                    "X-Canva-Worker-Secret": shared,
                    "X-Worker-Shared-Secret": shared,
                })
            status, content_type, body, response_headers = request(base + "/", headers)
            entry = {"path": "/", "http_status": status, "content_type": content_type}
            if status in (200, 301, 302, 303, 307, 308):
                parser = RouteParser()
                try:
                    parser.feed(body.decode("utf-8", errors="replace"))
                except Exception:
                    pass
                entry["body_mentions_oauth"] = bool(re.search(rb"(?i)oauth|authorize|canva", body))
                report["worker"]["routes_discovered_from_root"] = sorted(parser.routes)
                preview = re.sub(rb"\s+", b" ", body[:1500]).decode("utf-8", errors="replace")
                for name in SECRET_NAMES:
                    secret = os.environ.get(name, "")
                    if secret:
                        preview = preview.replace(secret, "[REDACTED]")
                preview = re.sub(r"(?i)(client_secret|access_token|refresh_token|authorization_code|state)(\s*[=:]\s*)[^&\s\"']+", r"\1\2[REDACTED]", preview)
                entry["sanitized_root_preview"] = preview[:600]
            report["worker"]["probes"].append(entry)

            # Do not follow OAuth redirect: record destination host/path and query
            # key names only, never state, code, challenge, or token values.
            status, content_type, body, response_headers = request(
                base + "/authorize", headers, follow=False
            )
            auth_entry = {"path": "/authorize", "http_status": status, "content_type": content_type}
            location = response_headers.get("Location") if hasattr(response_headers, "get") else None
            if location:
                auth_entry["redirect_destination"] = sanitize_location(location)
                auth_entry["redirects_to_canva"] = "canva.com" in urlsplit(location).netloc.lower()
                # OAuth scope names are permission labels, not credentials. Record
                # only the labels so we can verify design creation/export scopes
                # without storing state, codes, tokens or other query values.
                requested_scopes = requested_scope_names(location)
                auth_entry["requested_scopes"] = requested_scopes
                required_scopes = {
                    "design:content:read", "design:content:write",
                    "design:meta:read", "asset:read", "asset:write",
                    "brandtemplate:meta:read", "brandtemplate:content:read",
                }
                auth_entry["required_scopes_present"] = sorted(required_scopes & set(requested_scopes))
                auth_entry["missing_scopes_for_automated_thumbnail"] = sorted(required_scopes - set(requested_scopes))
            if body:
                auth_entry["body_mentions_oauth"] = bool(re.search(rb"(?i)oauth|authorize|canva", body))
            report["worker"]["probes"].append(auth_entry)

            for path in (
                "/health", "/api/health", "/openapi.json",
                "/api/design", "/api/export", "/api/thumbnail",
                "/api/create-design", "/api/create-thumbnail",
                "/api/canva/design", "/api/canva/export", "/api/status",
            ):
                status, content_type, _, _ = request(base + path, headers, follow=True)
                report["worker"]["probes"].append({
                    "path": path,
                    "http_status": status,
                    "content_type": content_type,
                    "route_detected": status is not None and status != 404,
                })
    else:
        report["worker"]["url_validation"] = "missing_CANVA_WORKER_URL"

    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if account and token:
        url = "https://api.cloudflare.com/client/v4/accounts/" + account + "/workers/workers"
        status, content_type, body, _ = request(
            url,
            {"Authorization": "Bearer " + token, "Accept": "application/json"},
            timeout=12,
        )
        cf = {"http_status": status, "content_type": content_type}
        try:
            payload = json.loads(body.decode("utf-8", errors="replace"))
        except Exception:
            payload = {}
        cf_errors = payload.get("errors", []) if isinstance(payload, dict) else []
        if isinstance(cf_errors, list):
            cf["errors"] = [
                {"code": item.get("code"), "message": str(item.get("message", ""))[:250]}
                for item in cf_errors[:5] if isinstance(item, dict)
            ]
        if status == 200 and isinstance(payload, dict) and payload.get("success"):
            names = [
                str(item.get("id", ""))[:120]
                for item in payload.get("result", [])
                if isinstance(item, dict) and item.get("id")
            ]
            cf["status"] = "success"
            cf["worker_script_names"] = names[:50]
        else:
            cf["status"] = "api_error_or_insufficient_token_scope"
        report["cloudflare_workers_api"] = cf
    else:
        report["cloudflare_workers_api"]["status"] = "missing_cloudflare_credentials"

    output = Path("output")
    output.mkdir(parents=True, exist_ok=True)
    (output / "canva_worker_probe.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print("Canva Worker diagnostic completed.")
    print("Canva secret names present: " + ", ".join(report["canva_secret_names_present"]))
    print("Canva secret names missing: " + (", ".join(report["missing_canva_secret_names"]) or "none"))
    for probe in report["worker"]["probes"]:
        print(
            "Canva Worker " + str(probe.get("path")) + ": " +
            (str(probe.get("http_status")) if probe.get("http_status") is not None else "no response")
        )
        if probe.get("redirects_to_canva"):
            print("Canva OAuth authorize route: redirects to Canva (destination details in diagnostic artifact).")
    print("Cloudflare Workers API: " + str(report["cloudflare_workers_api"].get("status")))
    if report["cloudflare_workers_api"].get("errors"):
        for error in report["cloudflare_workers_api"]["errors"]:
            print("Cloudflare API error: " + str(error.get("code")) + " " + str(error.get("message"))[:250])
    print("Diagnostic saved to output/canva_worker_probe.json; no credentials or OAuth secrets were printed.")


if __name__ == "__main__":
    main()
