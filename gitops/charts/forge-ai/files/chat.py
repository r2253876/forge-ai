"""Forge Chat — demo team app in team-demo. Talks only to the Forge AI gateway, never to OpenAI directly.
Served at http://<ingress-ip>/ai . Pure Python standard library."""
import http.server
import json
import os
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY_URL", "http://ai-gateway.forge-ai.svc.cluster.local/v1/chat/completions")
TEAM = os.environ.get("TEAM", "team-demo")
PORT = int(os.environ.get("PORT", "8080"))
SYSTEM = ("You are Forge Copilot (preview), the assistant of the Forge AI internal developer platform "
          "(Azure AKS + AWS EKS, Terraform, GitHub Actions with OIDC, Argo CD GitOps, Kyverno, Crossplane, Backstage). "
          "Answer briefly and practically.")

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Forge Chat</title><style>
body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:760px;margin:40px auto;padding:0 16px;color:#1f2937}
h1{color:#1F3A5F;margin-bottom:4px}.sub{color:#6b7280;margin-top:0}
textarea{width:100%;height:110px;font:inherit;padding:10px;border:1px solid #cbd5e1;border-radius:8px}
button{margin-top:8px;padding:10px 18px;border:0;border-radius:8px;background:#1F3A5F;color:#fff;font:inherit;cursor:pointer}
#out{white-space:pre-wrap;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:14px;margin-top:16px;min-height:60px}
.meta{font-size:13px;color:#475569;margin-top:8px}</style></head><body>
<h1>Forge Chat</h1><p class="sub">team-demo &rarr; Forge AI gateway (keyless, PII masking, token budget) &rarr; Azure OpenAI</p>
<textarea id="q" placeholder="Ask about the platform. Try including an email or phone number to see the masking."></textarea>
<button onclick="ask()">Ask</button><div id="out"></div><div class="meta" id="meta"></div>
<script>
async function ask(){const q=document.getElementById('q').value;const out=document.getElementById('out');const meta=document.getElementById('meta');
out.textContent='Thinking...';meta.textContent='';
try{const r=await fetch('/ai/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q})});
const d=await r.json();out.textContent=d.answer||d.error;
meta.textContent=d.answer?`tokens used: ${d.tokens} · personal data masked before sending: ${d.pii_masked} · team tokens left today: ${d.tokens_left}`:'';}
catch(e){out.textContent='Error: '+e}}
</script></body></html>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/healthz":
            return self._json(200, {"status": "ok"})
        if self.path in ("/ai", "/ai/"):
            data = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/ai/ask":
            return self._json(404, {"error": "not found"})
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))["question"].strip()
        except (ValueError, KeyError, AttributeError):
            return self._json(400, {"error": "send JSON {\"question\": ...}"})
        if not q:
            return self._json(400, {"error": "empty question"})
        body = json.dumps({"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": q[:4000]}]}).encode()
        req = urllib.request.Request(GATEWAY, data=body, headers={"Content-Type": "application/json", "X-Forge-Team": TEAM})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
                return self._json(200, {"answer": d["choices"][0]["message"]["content"],
                                        "tokens": d.get("usage", {}).get("total_tokens", 0),
                                        "pii_masked": r.headers.get("X-Forge-PII-Masked", "0"),
                                        "tokens_left": r.headers.get("X-Forge-Tokens-Left", "?")})
        except urllib.error.HTTPError as e:
            try:
                err = json.load(e).get("error", str(e))
            except ValueError:
                err = str(e)
            return self._json(e.code, {"error": f"gateway: {err}"})
        except Exception as e:
            return self._json(502, {"error": f"gateway unreachable: {e}"})


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
