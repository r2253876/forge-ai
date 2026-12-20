"""Pathwright Copilot (Forge Chat) — demo team app in team-demo. Talks only to the Forge AI gateway, never to OpenAI directly.
Served at http://<ingress-ip>/ai . Pure Python standard library."""
import http.server
import json
import os
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY_URL", "http://ai-gateway.forge-ai.svc.cluster.local/v1/chat/completions")
TEAM = os.environ.get("TEAM", "team-demo")
PORT = int(os.environ.get("PORT", "8080"))
DAILY_TOKENS = int(os.environ.get("TEAM_DAILY_TOKENS", "50000"))
SYSTEM = ("You are Pathwright Copilot, the assistant of Pathwright, an internal developer platform "
          "(Azure AKS + AWS EKS, Terraform, GitHub Actions with OIDC, Argo CD GitOps, Kyverno, Crossplane, Backstage). "
          "Answer briefly and practically. Use short paragraphs, bullet lists and `code` where helpful.")

PAGE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pathwright Copilot</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='9' fill='%237c6cff'/%3E%3Cpath d='M8 23c4-1 5-6 8-8s6-2 8-6' stroke='white' stroke-width='2.6' fill='none' stroke-linecap='round'/%3E%3Ccircle cx='8' cy='23' r='2.4' fill='white'/%3E%3Ccircle cx='24' cy='9' r='2.4' fill='white'/%3E%3C/svg%3E">
<style>
:root{--bg:#070a17;--panel:rgba(20,26,52,.72);--line:rgba(140,150,220,.16);--text:#eef0fb;--muted:#9098bf;--a1:#7c6cff;--a2:#22d3ee;--a3:#f472b6;--ok:#34d399;--warn:#fbbf24}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;font-family:"Segoe UI Variable","Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--text);background:var(--bg);display:flex;flex-direction:column;overflow:hidden}
.aurora{position:fixed;inset:0;z-index:-1;overflow:hidden}
.aurora i{position:absolute;border-radius:50%;filter:blur(90px);opacity:.55;animation:drift 22s ease-in-out infinite alternate}
.aurora i:nth-child(1){width:620px;height:620px;background:#4c3ad9;left:-160px;top:-220px}
.aurora i:nth-child(2){width:520px;height:520px;background:#0e7490;right:-140px;top:60px;animation-duration:26s}
.aurora i:nth-child(3){width:460px;height:460px;background:#9d2a7a;left:35%;bottom:-300px;opacity:.35;animation-duration:30s}
@keyframes drift{to{transform:translate(60px,40px) scale(1.08)}}
.grid{position:fixed;inset:0;z-index:-1;background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);background-size:48px 48px;mask-image:radial-gradient(ellipse at 50% 0%,#000 10%,transparent 70%);opacity:.35}
header{display:flex;align-items:center;gap:14px;padding:14px 28px;border-bottom:1px solid var(--line);background:rgba(7,10,23,.55);backdrop-filter:blur(14px)}
.logo{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,var(--a1),var(--a2));display:grid;place-items:center;box-shadow:0 8px 30px rgba(124,108,255,.5)}
.brand b{font-size:18px;letter-spacing:.3px}.brand b em{font-style:normal;background:linear-gradient(90deg,var(--a2),var(--a1));-webkit-background-clip:text;background-clip:text;color:transparent}
.brand small{display:block;color:var(--muted);font-size:12px}
.right{margin-left:auto;display:flex;gap:8px;align-items:center}
.chip{font-size:12px;padding:6px 11px;border-radius:999px;border:1px solid var(--line);color:var(--muted);background:rgba(255,255,255,.03);white-space:nowrap}
.chip i{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--ok);margin-right:6px;box-shadow:0 0 10px var(--ok);animation:pulse 2s infinite}
@keyframes pulse{50%{opacity:.4}}
.newchat{cursor:pointer;color:var(--text);background:linear-gradient(135deg,rgba(124,108,255,.25),rgba(34,211,238,.18));border-color:rgba(124,108,255,.45)}
main{flex:1;width:100%;max-width:920px;margin:0 auto;padding:10px 20px 0;display:flex;flex-direction:column;min-height:0}
#log{flex:1;overflow-y:auto;padding:14px 6px 10px 0;scroll-behavior:smooth}
#log::-webkit-scrollbar{width:8px}#log::-webkit-scrollbar-thumb{background:#232c55;border-radius:8px}
.hero{text-align:center;padding:5vh 10px 10px}
.badge{display:inline-flex;gap:8px;align-items:center;font-size:12.5px;color:#cfd3ff;padding:6px 14px;border-radius:999px;border:1px solid rgba(124,108,255,.4);background:rgba(124,108,255,.12);margin-bottom:18px}
.hero h1{font-size:clamp(32px,5vw,52px);line-height:1.08;margin:0 0 14px;letter-spacing:-1px;font-weight:750}
.hero h1 span{background:linear-gradient(90deg,var(--a2),var(--a1) 45%,var(--a3));-webkit-background-clip:text;background-clip:text;color:transparent;background-size:200% auto;animation:shine 6s linear infinite}
@keyframes shine{to{background-position:200% center}}
.hero p{color:var(--muted);margin:0 auto 30px;max-width:560px;font-size:16px;line-height:1.55}
.sugg{display:grid;grid-template-columns:repeat(2,1fr);gap:14px;max-width:720px;margin:0 auto;text-align:left}
.card{all:unset;cursor:pointer;display:flex;gap:14px;align-items:flex-start;padding:16px 18px;border-radius:16px;border:1px solid var(--line);background:var(--panel);backdrop-filter:blur(10px);transition:.2s;position:relative;overflow:hidden}
.card:before{content:"";position:absolute;inset:0;border-radius:16px;padding:1px;background:linear-gradient(135deg,var(--a1),transparent 40%,var(--a2));-webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask-composite:exclude;opacity:0;transition:.2s}
.card:hover{transform:translateY(-3px);box-shadow:0 14px 40px rgba(124,108,255,.22)}.card:hover:before{opacity:1}
.ic{flex:none;width:38px;height:38px;border-radius:11px;display:grid;place-items:center;font-size:18px;background:rgba(255,255,255,.06)}
.card b{display:block;font-size:14.5px;font-weight:600}.card span{display:block;color:var(--muted);font-size:12.5px;margin-top:3px;line-height:1.4}
.feats{display:flex;justify-content:center;gap:26px;flex-wrap:wrap;margin-top:30px;color:var(--muted);font-size:12.5px}
.feats div{display:flex;gap:7px;align-items:center}.feats b{color:var(--text);font-weight:600}
.msg{display:flex;gap:12px;margin:20px 0;animation:in .3s ease}
@keyframes in{from{opacity:0;transform:translateY(8px)}to{opacity:1}}
.av{flex:none;width:34px;height:34px;border-radius:11px;display:grid;place-items:center;font-size:12px;font-weight:700}
.user{flex-direction:row-reverse}.user .av{background:#252f58;color:#cdd4f7}
.bot .av{background:linear-gradient(135deg,var(--a1),var(--a2))}
.bubble{max-width:80%;padding:13px 17px;border-radius:18px;line-height:1.6;font-size:15px;overflow-wrap:anywhere}
.user .bubble{background:linear-gradient(135deg,#6a5af9,#4f46e5);border-top-right-radius:5px;box-shadow:0 8px 26px rgba(99,88,249,.3)}
.bot .bubble{background:var(--panel);border:1px solid var(--line);border-top-left-radius:5px;backdrop-filter:blur(10px)}
.bubble p{margin:0 0 9px}.bubble p:last-of-type{margin-bottom:0}.bubble ul,.bubble ol{margin:4px 0 9px;padding-left:22px}.bubble li{margin:3px 0}
.bubble h3{font-size:15.5px;margin:10px 0 6px}
.bubble code{background:rgba(5,8,22,.75);border:1px solid var(--line);padding:1px 6px;border-radius:6px;font-family:"Cascadia Code",Consolas,monospace;font-size:13px;color:#c7d2fe}
.pre{position:relative;margin:8px 0}.bubble pre{background:#050816;border:1px solid var(--line);padding:14px;border-radius:12px;overflow-x:auto;margin:0}
.bubble pre code{border:0;padding:0;background:none;color:#e2e8f0}
.copy{position:absolute;top:8px;right:8px;font-size:11px;padding:4px 9px;border-radius:7px;border:1px solid var(--line);background:#121935;color:var(--muted);cursor:pointer}
.tags{display:flex;gap:7px;flex-wrap:wrap;margin-top:12px}
.tag{font-size:11.5px;padding:4px 10px;border-radius:999px;background:rgba(255,255,255,.05);border:1px solid var(--line);color:var(--muted)}
.tag.pii{color:var(--warn);border-color:rgba(251,191,36,.4);background:rgba(251,191,36,.09)}
.err{color:#fca5a5}
.dots span{display:inline-block;width:8px;height:8px;margin-right:5px;border-radius:50%;background:linear-gradient(135deg,var(--a1),var(--a2));animation:b 1.1s infinite}
.dots span:nth-child(2){animation-delay:.15s}.dots span:nth-child(3){animation-delay:.3s}
@keyframes b{0%,80%,100%{opacity:.3;transform:translateY(0)}40%{opacity:1;transform:translateY(-5px)}}
footer{width:100%;max-width:920px;margin:0 auto;padding:8px 20px 16px}
.box{display:flex;gap:10px;align-items:flex-end;padding:10px 10px 10px 14px;border-radius:20px;border:1px solid var(--line);background:rgba(16,22,46,.88);box-shadow:0 18px 50px rgba(0,0,0,.45);transition:.2s}
.box:focus-within{border-color:rgba(124,108,255,.7);box-shadow:0 18px 50px rgba(0,0,0,.45),0 0 0 4px rgba(124,108,255,.15)}
textarea{flex:1;resize:none;border:0;outline:0;background:transparent;color:var(--text);font:inherit;font-size:15px;max-height:180px;padding:9px 0}
textarea::placeholder{color:#636c94}
#send{border:0;cursor:pointer;width:46px;height:46px;border-radius:14px;background:linear-gradient(135deg,var(--a1),var(--a2));color:#fff;display:grid;place-items:center;transition:.2s;box-shadow:0 6px 20px rgba(124,108,255,.45)}
#send:hover{transform:scale(1.05)}#send:disabled{opacity:.4;cursor:default;transform:none}
.below{display:flex;align-items:center;gap:12px;margin-top:10px;font-size:12px;color:var(--muted)}
.bar{flex:1;max-width:260px;height:6px;border-radius:9px;background:#1a2147;overflow:hidden}.bar div{height:100%;width:100%;background:linear-gradient(90deg,var(--ok),var(--a2));transition:width .5s}
.below .sp{margin-left:auto}
@media(max-width:640px){.sugg{grid-template-columns:1fr}.chip:not(.newchat){display:none}.feats{display:none}.below .sp{display:none}header{padding:12px 16px}}
</style></head><body>
<div class="aurora"><i></i><i></i><i></i></div><div class="grid"></div>
<header><div class="logo"><svg width="22" height="22" viewBox="0 0 32 32"><path d="M6 25c5-1 6-7 10-9.5S23 13 26 7" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round" stroke-dasharray="1 5.5"/><circle cx="6" cy="25" r="3" fill="#fff"/><circle cx="26" cy="7" r="3" fill="#fff"/></svg></div>
<div class="brand"><b>Path<em>wright</em></b><small>Internal developer platform</small></div>
<div class="right"><span class="chip"><i></i>Copilot online</span><span class="chip">🔒 Keyless &amp; private</span><button class="chip newchat" id="new">＋ New chat</button></div></header>
<main><div id="log"></div></main>
<footer><div class="box"><textarea id="q" rows="1" placeholder="Ask Pathwright Copilot anything about building, shipping or running your app…"></textarea>
<button id="send" title="Send"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></div>
<div class="below"><span>Team AI budget today</span><div class="bar"><div id="bar"></div></div><span id="left"></span><span class="sp">Enter to send · Shift+Enter for a new line</span></div></footer>
<template id="welcome"><div class="hero" id="hero"><div class="badge">✨ Pathwright Copilot</div>
<h1>Build on the <span>paved path</span>,<br>ship with confidence.</h1>
<p>Your AI guide to the platform: golden paths, GitOps, guardrails and both clouds, in plain language.</p>
<div class="sugg">
<button class="card" data-q="Explain GitOps in two lines."><div class="ic">🔁</div><div><b>Explain GitOps</b><span>The idea behind every deploy, in two lines</span></div></button>
<button class="card" data-q="How do I deploy a new service on Pathwright? Give me short steps."><div class="ic">🚀</div><div><b>Ship a new service</b><span>From template to running app, step by step</span></div></button>
<button class="card" data-q="Why is keyless login with OIDC safer than storing cloud keys in CI?"><div class="ic">🔑</div><div><b>Keyless by design</b><span>Why OIDC beats stored cloud keys</span></div></button>
<button class="card" data-q="My email is rahul@example.com and card 4111 1111 1111 1111. Summarise what you received."><div class="ic">🛡️</div><div><b>Try the privacy shield</b><span>Personal data is masked before it leaves</span></div></button>
</div>
<div class="feats"><div>☁️ <b>Azure + AWS</b></div><div>🧭 <b>Golden paths</b></div><div>📜 <b>Policy guardrails</b></div><div>💸 <b>Cost-aware</b></div></div></div></template>
<script>
const BUDGET=__BUDGET__,log=document.getElementById('log'),q=document.getElementById('q'),send=document.getElementById('send');
let history=[];
const esc=s=>s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function md(t){const blocks=[];t=esc(t).replace(/```[a-z0-9_-]*\n?([\s\S]*?)```/gi,(_,c)=>{blocks.push('<div class="pre"><button class="copy">Copy</button><pre><code>'+c.replace(/\n$/,'')+'</code></pre></div>');return '\u0000'+(blocks.length-1)+'\u0000'});
 t=t.replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\*\*([^*]+)\*\*/g,'<b>$1</b>');
 let html='',list=null;for(const line of t.split('\n')){const ul=line.match(/^\s*[-*]\s+(.*)/),ol=line.match(/^\s*\d+[.)]\s+(.*)/),h=line.match(/^#{1,4}\s+(.*)/);
  const want=ul?'ul':ol?'ol':null;if(list&&want!==list){html+='</'+list+'>';list=null}
  if(want){if(!list){html+='<'+want+'>';list=want}html+='<li>'+(ul||ol)[1]+'</li>'}else if(h)html+='<h3>'+h[1]+'</h3>';else if(line.trim())html+='<p>'+line+'</p>'}
 if(list)html+='</'+list+'>';return html.replace(/<p>\u0000(\d+)\u0000<\/p>|\u0000(\d+)\u0000/g,(_,a,b)=>blocks[a??b])}
function welcome(){log.innerHTML='';log.appendChild(document.getElementById('welcome').content.cloneNode(true));
 log.querySelectorAll('.card').forEach(x=>x.onclick=()=>ask(x.dataset.q));history=[]}
function add(role,html){document.getElementById('hero')?.remove();const m=document.createElement('div');m.className='msg '+role;
 m.innerHTML='<div class="av">'+(role==='user'?'You':'<svg width="16" height="16" viewBox="0 0 32 32"><path d="M6 25c5-1 6-7 10-9.5S23 13 26 7" stroke="#fff" stroke-width="3.4" fill="none" stroke-linecap="round"/></svg>')+'</div><div class="bubble">'+html+'</div>';
 log.appendChild(m);log.scrollTop=log.scrollHeight;return m.querySelector('.bubble')}
async function ask(text){text=(text??q.value).trim();if(!text||send.disabled)return;q.value='';grow();add('user',esc(text).replace(/\n/g,'<br>'));
 const b=add('bot','<span class="dots"><span></span><span></span><span></span></span>');send.disabled=true;
 try{const r=await fetch('/ai/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:text,history:history.slice(-6)})});
  const d=await r.json();if(!d.answer){b.innerHTML='<span class="err">'+esc(d.error||'Something went wrong')+'</span>';return}
  history.push({role:'user',content:text},{role:'assistant',content:d.answer});
  const pii=+d.pii_masked||0;b.innerHTML=md(d.answer)+'<div class="tags"><span class="tag">⚡ '+d.tokens+' tokens</span>'+
   (pii?'<span class="tag pii">🛡️ '+pii+' personal item'+(pii>1?'s':'')+' masked before leaving the cluster</span>':'<span class="tag">🛡️ No personal data detected</span>')+'</div>';
  b.querySelectorAll('.copy').forEach(c=>c.onclick=()=>{navigator.clipboard?.writeText(c.nextElementSibling.innerText);c.textContent='Copied';setTimeout(()=>c.textContent='Copy',1400)});
  const left=+d.tokens_left;if(!isNaN(left))setBudget(left);
 }catch(e){b.innerHTML='<span class="err">Network error: '+esc(String(e))+'</span>'}
 finally{send.disabled=false;q.focus();log.scrollTop=log.scrollHeight}}
function setBudget(left){document.getElementById('left').textContent=left.toLocaleString()+' tokens left';document.getElementById('bar').style.width=Math.max(2,100*left/BUDGET)+'%'}
function grow(){q.style.height='auto';q.style.height=Math.min(q.scrollHeight,180)+'px'}
q.addEventListener('input',grow);q.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();ask()}});
send.onclick=()=>ask();document.getElementById('new').onclick=welcome;setBudget(BUDGET);welcome();q.focus();
</script></body></html>
'''.replace("__BUDGET__", str(DAILY_TOKENS))


def clean_history(h):
    """Keep only the last few well-formed user/assistant turns, so the chat can follow up on earlier answers."""
    out = []
    if isinstance(h, list):
        for m in h[-6:]:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
                out.append({"role": m["role"], "content": m["content"][:4000]})
    return out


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
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return self.wfile.write(data)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/ai/ask":
            return self._json(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            q = req["question"].strip()
        except (ValueError, KeyError, AttributeError, TypeError):
            return self._json(400, {"error": "send JSON {\"question\": ...}"})
        if not q:
            return self._json(400, {"error": "empty question"})
        messages = [{"role": "system", "content": SYSTEM}] + clean_history(req.get("history")) + \
                   [{"role": "user", "content": q[:4000]}]
        body = json.dumps({"messages": messages}).encode()
        call = urllib.request.Request(GATEWAY, data=body, headers={"Content-Type": "application/json", "X-Forge-Team": TEAM})
        try:
            with urllib.request.urlopen(call, timeout=90) as r:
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
            if e.code == 429:
                err = "Your team has used today's AI budget. It resets at midnight UTC."
            return self._json(e.code, {"error": err if isinstance(err, str) else json.dumps(err)})
        except Exception as e:
            return self._json(502, {"error": f"The AI gateway is not reachable right now ({e})."})


if __name__ == "__main__":
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
