"""Forge AI gateway — one internal, OpenAI-compatible endpoint in front of Azure OpenAI.

  * Keyless: signs in to Azure OpenAI with AKS workload identity (federated token -> Entra ID token).
  * Guardrail: masks personal data (email, phone, card, Aadhaar, PAN) in prompts before they leave the cluster.
  * FinOps: per-team daily token budget (header X-Forge-Team); usage per team at GET /stats.
  * Pure Python standard library: runs on the official python:3.12-slim image, no pip install.
"""
import datetime
import http.server
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = os.environ["OPENAI_ENDPOINT"].rstrip("/")
DEPLOYMENT = os.environ["OPENAI_DEPLOYMENT"]
REASONING_EFFORT = os.environ.get("REASONING_EFFORT", "low")   # used only if the model accepts it
DAILY_TOKENS = int(os.environ.get("TEAM_DAILY_TOKENS", "50000"))
MAX_TOKENS = int(os.environ.get("MAX_TOKENS_PER_REQUEST", "2000"))
AUTHORITY = os.environ.get("AZURE_AUTHORITY_HOST", "https://login.microsoftonline.com/").rstrip("/")
SCOPE = "https://cognitiveservices.azure.com/.default"
PORT = int(os.environ.get("PORT", "8080"))

PII = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("CARD", re.compile(r"\b\d{4}[ -]?(?:\d{6}[ -]?\d{5}|\d{4}[ -]?\d{4}[ -]?\d{1,4})\b")),   # before Aadhaar: 13-16 digits
    ("AADHAAR", re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("PHONE", re.compile(r"(?<!\w)\+?\d[\d -]{8,13}\d\b")),
]

_lock = threading.Lock()
_token = {"value": None, "expires": 0.0}
_send_effort = {"on": bool(REASONING_EFFORT)}   # switched off automatically if the model rejects it
_usage = {}   # team -> {"day": "YYYY-MM-DD", "tokens": int, "requests": int, "pii_masked": int, "blocked": int}


def log(**fields):
    fields["ts"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    print(json.dumps(fields), flush=True)


def entra_token():
    """Exchange the projected Kubernetes token for an Entra ID access token (cached)."""
    with _lock:
        if _token["value"] and time.time() < _token["expires"] - 300:
            return _token["value"]
    with open(os.environ["AZURE_FEDERATED_TOKEN_FILE"]) as f:
        assertion = f.read().strip()
    body = urllib.parse.urlencode({
        "grant_type": "client_credentials",
        "client_id": os.environ["AZURE_CLIENT_ID"],
        "scope": SCOPE,
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion,
    }).encode()
    url = f"{AUTHORITY}/{os.environ['AZURE_TENANT_ID']}/oauth2/v2.0/token"
    with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=20) as r:
        data = json.load(r)
    with _lock:
        _token["value"] = data["access_token"]
        _token["expires"] = time.time() + int(data.get("expires_in", 3600))
    return _token["value"]


def mask(text):
    count = 0
    for label, rx in PII:
        text, n = rx.subn(f"[{label}]", text)
        count += n
    return text, count


def team_usage(team):
    today = datetime.date.today().isoformat()
    u = _usage.get(team)
    if not u or u["day"] != today:
        u = _usage[team] = {"day": today, "tokens": 0, "requests": 0, "pii_masked": 0, "blocked": 0}
    return u


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "forge-ai-gateway/1.0"

    def _send(self, status, obj, extra=None):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):   # quiet default access log; we log JSON ourselves
        pass

    def do_GET(self):
        if self.path == "/healthz":
            return self._send(200, {"status": "ok"})
        if self.path == "/stats":
            with _lock:
                return self._send(200, {"daily_token_budget": DAILY_TOKENS, "model": DEPLOYMENT, "teams": _usage})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": "use POST /v1/chat/completions"})
        team = self.headers.get("X-Forge-Team", "").strip()
        if not re.fullmatch(r"[a-z0-9-]{2,40}", team or ""):
            return self._send(400, {"error": "header X-Forge-Team (your team name) is required"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            messages = req["messages"]
        except (ValueError, KeyError):
            return self._send(400, {"error": "body must be JSON with a 'messages' list"})
        with _lock:
            u = team_usage(team)
            if u["tokens"] >= DAILY_TOKENS:
                u["blocked"] += 1
                log(event="budget_exceeded", team=team, used=u["tokens"])
                return self._send(429, {"error": f"daily token budget of {DAILY_TOKENS} reached for team {team}"})
        masked = 0
        for m in messages:
            if isinstance(m.get("content"), str):
                m["content"], n = mask(m["content"])
                masked += n
        # Azure OpenAI v1 API: no api-version, deployment name goes in "model". max_completion_tokens works for
        # classic and reasoning (GPT-5 / o-series) models; reasoning_effort only for the latter.
        limit = min(int(req.get("max_completion_tokens", req.get("max_tokens", MAX_TOKENS))), MAX_TOKENS)
        payload = {"model": DEPLOYMENT, "messages": messages, "max_completion_tokens": limit}
        url = f"{ENDPOINT}/openai/v1/chat/completions"
        started = time.time()
        try:
            result = self._call(url, payload)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:500]
            log(event="upstream_error", team=team, status=e.code, detail=detail)
            return self._send(502, {"error": "model call failed", "status": e.code, "detail": detail})
        except Exception as e:   # network, token exchange
            log(event="gateway_error", team=team, error=str(e))
            return self._send(502, {"error": "gateway error", "detail": str(e)})
        tokens = int(result.get("usage", {}).get("total_tokens", 0))
        with _lock:
            u = team_usage(team)
            u["tokens"] += tokens
            u["requests"] += 1
            u["pii_masked"] += masked
            left = max(DAILY_TOKENS - u["tokens"], 0)
        log(event="completion", team=team, tokens=tokens, pii_masked=masked,
            latency_ms=int((time.time() - started) * 1000), model=DEPLOYMENT)
        return self._send(200, result, {"X-Forge-PII-Masked": masked, "X-Forge-Tokens-Left": left})

    def _call(self, url, payload):
        """POST to the model; if it rejects reasoning_effort, stop sending it and retry once."""
        body = dict(payload)
        if _send_effort["on"]:
            body["reasoning_effort"] = REASONING_EFFORT
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
            "Authorization": f"Bearer {entra_token()}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 400 and _send_effort["on"]:
                detail = e.read().decode(errors="replace")
                if "reasoning_effort" in detail:
                    _send_effort["on"] = False
                    log(event="reasoning_effort_disabled", reason=detail[:200])
                    return self._call(url, payload)
                raise urllib.error.HTTPError(e.url, e.code, e.msg, e.hdrs, __import__("io").BytesIO(detail.encode()))
            raise


if __name__ == "__main__":
    log(event="start", port=PORT, model=DEPLOYMENT, endpoint=ENDPOINT, daily_token_budget=DAILY_TOKENS)
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
