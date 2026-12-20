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
PLATFORM_API = os.environ.get("PLATFORM_API_URL", "http://pathwright-api.pathwright.svc.cluster.local").rstrip("/")
SYSTEM = ("You are Pathwright Copilot, the assistant of Pathwright, an internal developer platform "
          "(Azure AKS + AWS EKS, Terraform, GitHub Actions with OIDC, Argo CD GitOps, Kyverno, Crossplane, Backstage). "
          "Answer briefly and practically. Use short paragraphs, bullet lists and `code` where helpful. "
          "Developers can create team spaces and, in Azure, storage accounts, PostgreSQL and VMs, and in AWS, "
          "S3 buckets, DynamoDB tables, RDS PostgreSQL and EC2 instances themselves in the Self-service tab of "
          "this site, with the estimated cost shown; point them there when they ask for one.")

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
.tabs{display:flex;gap:4px;margin-left:28px;padding:4px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.03)}
.tab{all:unset;cursor:pointer;padding:7px 14px;border-radius:9px;font-size:13.5px;color:var(--muted);transition:.15s}
.tab.on{color:#fff;background:linear-gradient(135deg,rgba(124,108,255,.55),rgba(34,211,238,.35));box-shadow:0 4px 14px rgba(124,108,255,.3)}
.view{flex:1;display:flex;flex-direction:column;min-height:0}.view[hidden]{display:none}
#ss{flex:1;overflow-y:auto;padding:26px 20px 40px}.wrap{max-width:1040px;margin:0 auto}
.sshead h2{font-size:28px;margin:0 0 6px;letter-spacing:-.5px}.sshead p{color:var(--muted);margin:0 0 22px}
.cat{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
.filters{display:flex;gap:8px;margin:0 0 16px;flex-wrap:wrap}
.fbtn{all:unset;cursor:pointer;font-size:13px;padding:7px 14px;border-radius:999px;border:1px solid var(--line);color:var(--muted);background:rgba(255,255,255,.03)}
.fbtn.on{color:#fff;border-color:rgba(124,108,255,.6);background:rgba(124,108,255,.2)}
.cloud{font-size:10.5px;letter-spacing:.6px;text-transform:uppercase;padding:3px 8px;border-radius:999px;border:1px solid var(--line);color:var(--muted);margin-left:auto;align-self:flex-start}
.cloud.Azure{color:#7dd3fc;border-color:rgba(125,211,252,.35)}.cloud.AWS{color:#fdba74;border-color:rgba(253,186,116,.35)}.cloud.Kubernetes{color:#c4b5fd;border-color:rgba(196,181,253,.35)}
.item.off{opacity:.55}.note{font-size:12px;color:var(--warn)}
.costbar{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:26px 0 0}
.kpi{border:1px solid var(--line);border-radius:16px;padding:16px 18px;background:var(--panel);backdrop-filter:blur(10px)}
.kpi span{display:block;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.6px}
.kpi b{display:block;font-size:26px;margin-top:6px;letter-spacing:-.5px}.kpi small{color:var(--muted);font-size:12px}
.warnbox{margin-top:14px;padding:10px 14px;border-radius:12px;border:1px solid rgba(251,191,36,.35);background:rgba(251,191,36,.07);color:var(--warn);font-size:13px}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}td.nw{white-space:nowrap}
.item{border:1px solid var(--line);border-radius:18px;background:var(--panel);backdrop-filter:blur(10px);padding:20px;display:flex;flex-direction:column;gap:10px;transition:.2s}
.item:hover{transform:translateY(-3px);box-shadow:0 14px 40px rgba(124,108,255,.18);border-color:rgba(124,108,255,.45)}
.item .top{display:flex;align-items:center;gap:12px}.item .big{font-size:24px;width:46px;height:46px;border-radius:13px;display:grid;place-items:center;background:rgba(255,255,255,.06)}
.item h3{margin:0;font-size:15.5px}.price{font-size:12px;color:var(--ok);margin-top:2px}
.item p{margin:0;color:var(--muted);font-size:13.5px;line-height:1.5}
.item ul{margin:0;padding-left:18px;color:#c6cbe6;font-size:12.8px;line-height:1.7;flex:1}
.btn{all:unset;cursor:pointer;text-align:center;padding:10px 14px;border-radius:12px;font-size:14px;font-weight:600;color:#fff;background:linear-gradient(135deg,var(--a1),var(--a2));box-shadow:0 6px 20px rgba(124,108,255,.35);transition:.15s}
.btn:hover{transform:translateY(-1px)}.btn.ghost{background:rgba(255,255,255,.05);box-shadow:none;border:1px solid var(--line);color:var(--text);font-weight:500}
.btn.danger{background:rgba(248,113,113,.12);border:1px solid rgba(248,113,113,.4);color:#fca5a5;box-shadow:none;font-weight:500;padding:6px 12px;font-size:12.5px}
.btn[disabled]{opacity:.45;pointer-events:none}
.res{margin-top:30px}.res h3{font-size:17px;margin:0 0 12px;display:flex;align-items:center;gap:10px}
.res h3 small{font-weight:400;color:var(--muted);font-size:12.5px}
table{width:100%;border-collapse:separate;border-spacing:0;border:1px solid var(--line);border-radius:16px;overflow:hidden;background:var(--panel);backdrop-filter:blur(10px)}
th,td{text-align:left;padding:12px 14px;font-size:13.5px;border-bottom:1px solid var(--line);vertical-align:middle}
th{color:var(--muted);font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.6px;background:rgba(255,255,255,.02)}
tr:last-child td{border-bottom:0}td .sub{display:block;color:var(--muted);font-size:12px;margin-top:2px}
td a{color:#a5b4fc;text-decoration:none}td a:hover{text-decoration:underline}
.st{display:inline-flex;align-items:center;gap:7px;font-size:12.5px;padding:4px 10px;border-radius:999px;border:1px solid var(--line)}
.st:before{content:"";width:7px;height:7px;border-radius:50%;background:currentColor}
.st.Ready{color:var(--ok);background:rgba(52,211,153,.08)}.st.Creating,.st.Deleting{color:var(--warn);background:rgba(251,191,36,.08)}
.st.Creating:before,.st.Deleting:before{animation:pulse 1s infinite}.st.Failed{color:#f87171;background:rgba(248,113,113,.08)}
.empty{padding:26px;text-align:center;color:var(--muted)}
.modal{position:fixed;inset:0;background:rgba(3,5,14,.65);backdrop-filter:blur(6px);display:grid;place-items:center;z-index:10;animation:in .2s}
.modal[hidden]{display:none}
.dlg{width:min(460px,92vw);border:1px solid rgba(124,108,255,.4);border-radius:20px;background:#0f1530;padding:24px;box-shadow:0 30px 80px rgba(0,0,0,.6)}
.dlg h3{margin:0 0 4px;font-size:19px}.dlg .muted{color:var(--muted);font-size:13px;margin:0 0 16px}
.dlg label{display:block;font-size:12.5px;color:var(--muted);margin:12px 0 6px}
.dlg input,.dlg select{width:100%;padding:11px 12px;border-radius:11px;border:1px solid var(--line);background:#0a0f24;color:var(--text);font:inherit;font-size:14px;outline:0}
.dlg input:focus,.dlg select:focus{border-color:var(--a1)}
.costbox{margin-top:16px;padding:12px 14px;border-radius:12px;background:rgba(52,211,153,.07);border:1px solid rgba(52,211,153,.3);font-size:13px;line-height:1.5}
.dlg .row{display:flex;gap:10px;justify-content:flex-end;margin-top:20px}.dlg .msg2{color:#fca5a5;font-size:13px;margin-top:10px}
.dlg{width:min(620px,94vw)}
.steps{display:flex;gap:8px;margin:0 0 18px;font-size:12.5px;color:var(--muted)}
.steps span{display:flex;align-items:center;gap:8px;padding:6px 12px;border-radius:999px;border:1px solid var(--line)}
.steps span b{display:grid;place-items:center;width:20px;height:20px;border-radius:50%;background:#1c2546;font-size:11px}
.steps span.on{color:#fff;border-color:rgba(124,108,255,.6);background:rgba(124,108,255,.16)}.steps span.on b{background:linear-gradient(135deg,var(--a1),var(--a2))}
.steps span.done b{background:var(--ok);color:#06281c}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:4px 14px}.grid2 .full{grid-column:1/-1}
.hint{font-size:12px;color:var(--muted);margin-top:6px;line-height:1.45}
.dlg select:disabled{opacity:.8}
.gets{margin-top:14px;padding:12px 14px;border-radius:12px;border:1px solid var(--line);background:rgba(255,255,255,.025);font-size:12.5px;color:#c6cbe6}
.gets b{color:var(--text)}.gets ul{margin:6px 0 0;padding-left:18px;line-height:1.7}
.sum{width:100%;border:0;background:none;backdrop-filter:none;margin:0 0 12px}.sum td{padding:7px 0;border-bottom:1px dashed var(--line);font-size:13.5px}
.sum td:first-child{color:var(--muted);width:34%}.sum tr:last-child td{border-bottom:0}
.bill{border:1px solid rgba(52,211,153,.3);background:rgba(52,211,153,.06);border-radius:14px;padding:4px 14px 12px}
.bill table{width:100%;border:0;background:none;backdrop-filter:none;border-radius:0}.bill td,.bill th{border-bottom:1px solid rgba(52,211,153,.15);padding:8px 0;font-size:13px}
.bill th{background:none;text-transform:none;letter-spacing:0;font-size:12px}.bill td.r,.bill th.r{text-align:right;font-variant-numeric:tabular-nums}
.bill tr.tot td{border-bottom:0;font-weight:700;font-size:14px;padding-top:10px}
.big3{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:10px 0 0}
.big3 div{border-radius:12px;background:rgba(255,255,255,.04);border:1px solid var(--line);padding:10px 12px}
.big3 span{display:block;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}.big3 b{font-size:19px;font-variant-numeric:tabular-nums}
.fine{font-size:11.5px;color:var(--muted);margin-top:10px;line-height:1.5}
.sshead{display:flex;align-items:flex-start;gap:20px}.sshead .btn{margin-left:auto;white-space:nowrap;flex:none;margin-top:6px}
.from{font-size:12px;color:var(--ok);margin-top:2px}
.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%);padding:12px 18px;border-radius:12px;background:#151c3d;border:1px solid var(--line);box-shadow:0 12px 40px rgba(0,0,0,.5);font-size:14px;z-index:20;animation:in .25s}
@media(max-width:1100px){.cat{grid-template-columns:repeat(2,1fr)}}@media(max-width:900px){.cat{grid-template-columns:1fr}.costbar{grid-template-columns:1fr}.tabs{margin-left:8px}}
@media(max-width:640px){.sugg{grid-template-columns:1fr}.chip:not(.newchat){display:none}.feats{display:none}.below .sp{display:none}header{padding:12px 16px}}
</style></head><body>
<div class="aurora"><i></i><i></i><i></i></div><div class="grid"></div>
<header><div class="logo"><svg width="22" height="22" viewBox="0 0 32 32"><path d="M6 25c5-1 6-7 10-9.5S23 13 26 7" stroke="#fff" stroke-width="3" fill="none" stroke-linecap="round" stroke-dasharray="1 5.5"/><circle cx="6" cy="25" r="3" fill="#fff"/><circle cx="26" cy="7" r="3" fill="#fff"/></svg></div>
<div class="brand"><b>Path<em>wright</em></b><small>Internal developer platform</small></div>
<nav class="tabs"><button class="tab on" data-v="chat">✨ Copilot</button><button class="tab" data-v="ss">🧱 Self-service</button></nav>
<div class="right"><span class="chip"><i></i>Copilot online</span><span class="chip">🔒 Keyless &amp; private</span><button class="chip newchat" id="new">＋ New chat</button></div></header>
<div class="view" id="v-chat"><main><div id="log"></div></main>
<footer><div class="box"><textarea id="q" rows="1" placeholder="Ask Pathwright Copilot anything about building, shipping or running your app…"></textarea>
<button id="send" title="Send"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg></button></div>
<div class="below"><span>Team AI budget today</span><div class="bar"><div id="bar"></div></div><span id="left"></span><span class="sp">Enter to send · Shift+Enter for a new line</span></div></footer></div>
<div class="view" id="v-ss" hidden><div id="ss"><div class="wrap">
<div class="sshead"><div><h2>Self-service</h2><p>Golden paths with guardrails built in: pick what you need in Azure or AWS, see the cost up front, and Pathwright builds it. Keyless and private by default. Prices are estimates at list price.</p></div><button class="btn" id="newres">＋ New resource</button></div>
<div class="filters" id="filters"></div><div class="cat" id="cat"></div>
<div class="costbar"><div class="kpi"><span>Running cost now</span><b id="k-hour">$0.000/h</b><small id="k-month">≈ $0 / month if left on</small></div>
<div class="kpi"><span>Spent so far</span><b id="k-sofar">$0.00</b><small>since each resource was created</small></div>
<div class="kpi"><span>Resources</span><b id="k-count">0</b><small id="k-split">across Azure, AWS and Kubernetes</small></div></div>
<div id="warn"></div>
<div class="res"><h3>Your resources <small id="rescount"></small></h3><div id="restable"><div class="empty">Loading…</div></div></div>
</div></div></div>
<div class="modal" id="modal" hidden><div class="dlg">
<div class="steps"><span id="s1"><b>1</b>Configure</span><span id="s2"><b>2</b>Review cost &amp; confirm</span></div>
<div id="w1"><h3>New resource</h3><p class="muted">Choose what to create. Only approved regions and sizes are offered.</p>
<div class="grid2">
<div class="full"><label>Resource</label><select id="f-type"></select></div>
<div><label>Region</label><select id="f-region"></select></div>
<div id="f-who"></div>
<div class="full"><label>Configuration</label><select id="f-opt"></select><div class="hint" id="f-optd"></div></div>
</div>
<div class="gets" id="f-gets"></div><div class="msg2" id="m-err"></div>
<div class="row"><button class="btn ghost" id="m-cancel">Cancel</button><button class="btn" id="m-next">Review cost →</button></div></div>
<div id="w2" hidden><h3>Review and confirm</h3><p class="muted">Nothing is created until you confirm.</p>
<table class="sum" id="r-sum"></table><div class="bill" id="r-bill"></div>
<div class="fine" id="r-fine"></div><div class="msg2" id="m-err2"></div>
<div class="row"><button class="btn ghost" id="m-back">← Back</button><button class="btn" id="m-ok">Confirm &amp; create</button></div></div>
</div></div>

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
send.onclick=()=>ask();
// ---------- views ----------
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>show(t.dataset.v));
function show(v){document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('on',t.dataset.v===v));
 document.getElementById('v-chat').hidden=v!=='chat';document.getElementById('v-ss').hidden=v!=='ss';
 document.getElementById('new').style.visibility=v==='chat'?'visible':'hidden';if(v==='ss'){loadCatalog();refresh()}else q.focus()}
// ---------- self-service ----------
let CAT=[],LIMITS={},RES=[],timer=null,pending=null,FILTER='All',REGIONS={};
const TYPE={team:'Team space',storage:'Storage account',postgres:'PostgreSQL',vm:'Virtual machine',s3:'S3 bucket',dynamodb:'DynamoDB table',rds:'RDS PostgreSQL',ec2:'EC2 instance'};
const ICON={team:'🧩',storage:'🗄️',postgres:'🐘',vm:'🖥️',s3:'🪣',dynamodb:'⚡',rds:'🐘',ec2:'🖥️'};
const money=(v,d=2)=>'$'+(+v||0).toFixed(d);
async function api(method,path,body){const r=await fetch('/ai/api'+path,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 const d=await r.json().catch(()=>({error:'Unexpected response ('+r.status+')'}));if(!r.ok)throw new Error(d.error||('HTTP '+r.status));return d}
async function loadCatalog(){if(CAT.length)return;try{const d=await api('GET','/catalog');CAT=d.catalog;LIMITS=d.limits;
 document.getElementById('filters').innerHTML=['All','Azure','AWS','Kubernetes'].map(f=>'<button class="fbtn'+(f===FILTER?' on':'')+'" data-f="'+f+'">'+f+'</button>').join('');
 document.querySelectorAll('.fbtn').forEach(b=>b.onclick=()=>{FILTER=b.dataset.f;document.querySelectorAll('.fbtn').forEach(x=>x.classList.toggle('on',x===b));renderCat()});renderCat()}
 catch(e){document.getElementById('cat').innerHTML='<div class="empty err">Self-service is not available: '+esc(e.message)+'</div>'}}
function renderCat(){document.getElementById('cat').innerHTML=CAT.filter(c=>FILTER==='All'||c.cloud===FILTER).map(c=>'<div class="item'+(c.available?'':' off')+'"><div class="top"><div class="big">'+c.icon+'</div><div><h3>'+esc(c.title)+'</h3><div class="from">'+(c.from_hour?'from '+money(c.from_hour,3)+'/hour':c.type==='team'?'Free':'≈ $0 when idle')+'</div></div><span class="cloud '+c.cloud+'">'+c.cloud+'</span></div><p>'+esc(c.summary)+'</p><ul>'+c.includes.map(i=>'<li>'+esc(i)+'</li>').join('')+'</ul>'+(c.available?'<div class="muted" style="font-size:12px;color:var(--muted)">Ready in '+esc(c.eta)+' · '+c.options.length+' size'+(c.options.length>1?'s':'')+' · '+c.regions.length+' region'+(c.regions.length>1?'s':'')+'</div><button class="btn" data-t="'+c.type+'">Configure</button>':'<div class="note">'+esc(c.unavailable_reason||'Not available')+'</div><button class="btn" disabled>Configure</button>')+'</div>').join('');
 document.querySelectorAll('#cat .btn[data-t]').forEach(b=>b.onclick=()=>openCreate(b.dataset.t))}
async function refresh(){clearTimeout(timer);try{const d=await api('GET','/resources');RES=d.resources;renderRes(d)}catch(e){document.getElementById('restable').innerHTML='<div class="empty err">'+esc(e.message)+'</div>'}
 if(!document.getElementById('v-ss').hidden)timer=setTimeout(refresh,RES.some(r=>r.status==='Creating'||r.status==='Deleting')?5000:15000)}
function ago(t){if(!t)return'';const s=(Date.now()-Date.parse(t))/1000;return isNaN(s)?'':s<60?'just now':s<3600?Math.round(s/60)+' min ago':s<86400?Math.round(s/3600)+' h ago':Math.round(s/86400)+' d ago'}
function renderRes(d){const T=d.totals||{};document.getElementById('k-hour').textContent=money(T.per_hour,3)+'/h';
 document.getElementById('k-month').textContent='≈ '+money(T.per_month,0)+' / month if left on';document.getElementById('k-sofar').textContent=money(T.so_far,2);
 document.getElementById('k-count').textContent=RES.length;const by=c=>RES.filter(r=>r.cloud===c).length;document.getElementById('k-split').textContent='Azure '+by('Azure')+' · AWS '+by('AWS')+' · Kubernetes '+by('Kubernetes');
 document.getElementById('warn').innerHTML=(d.warnings||[]).map(w=>'<div class="warnbox">⚠️ '+esc(w)+'</div>').join('');
 document.getElementById('rescount').textContent=RES.length?RES.length+' total':'';
 if(!RES.length){document.getElementById('restable').innerHTML='<div class="empty">Nothing yet. Create a team space to get started.</div>';return}
 document.getElementById('restable').innerHTML='<table><tr><th>Resource</th><th>Cloud</th><th>Team</th><th>Status</th><th>Cost / hour</th><th>So far</th><th>Created</th><th></th></tr>'+RES.map(r=>'<tr><td>'+ICON[r.type]+' <b>'+esc(r.name)+'</b><span class="sub">'+esc(TYPE[r.type])+' · '+esc(r.detail)+(r.portal?' · <a href="'+esc(r.portal)+'" target="_blank" rel="noopener">Open in '+(r.cloud==='AWS'?'AWS':'Azure')+' ↗</a>':'')+'</span></td><td class="nw"><span class="cloud '+r.cloud+'" style="margin:0">'+r.cloud+'</span>'+(r.region?'<span class="sub">'+esc(r.region)+'</span>':'')+'</td><td class="nw">'+esc(r.team)+'</td><td><span class="st '+r.status+'">'+esc(r.status)+'</span></td><td class="num">'+(r.price_hour?money(r.price_hour,3):'$0')+'</td><td class="num">'+money(r.cost_so_far,r.cost_so_far&&r.cost_so_far<0.01?4:2)+'</td><td class="nw">'+ago(r.created)+'</td><td style="text-align:right">'+(r.deletable&&r.status!=='Deleting'?'<button class="btn danger" data-t="'+r.type+'" data-n="'+esc(r.id||r.name)+'" data-l="'+esc(r.name)+'">Delete</button>':'')+'</td></tr>').join('')+'</table>';
 document.querySelectorAll('#restable .danger').forEach(b=>b.onclick=()=>del(b.dataset.t,b.dataset.n,b.dataset.l))}
let TEAMS=[],REQ=null;
const $=id=>document.getElementById(id);
function step(n){$('w1').hidden=n!==1;$('w2').hidden=n!==2;$('s1').className=n===1?'on':'done';$('s2').className=n===2?'on':''}
async function openCreate(type){const avail=CAT.filter(c=>c.available);if(!avail.length)return;
 $('f-type').innerHTML=['Kubernetes','Azure','AWS'].map(cl=>{const items=avail.filter(c=>c.cloud===cl);return items.length?'<optgroup label="'+cl+'">'+items.map(c=>'<option value="'+c.type+'">'+c.icon+'  '+esc(c.title)+'</option>').join('')+'</optgroup>':''}).join('');
 $('f-type').value=type&&avail.some(c=>c.type===type)?type:avail[0].type;
 try{TEAMS=(await api('GET','/teams')).teams}catch(e){TEAMS=[]}
 fill();step(1);$('modal').hidden=false}
function cur(){return CAT.find(c=>c.type===$('f-type').value)}
function fill(){const c=cur();$('m-err').textContent='';
 $('f-region').innerHTML=c.regions.map(r=>'<option>'+esc(r)+'</option>').join('');$('f-region').disabled=c.regions.length<2;
 $('f-who').innerHTML=c.type==='team'?'<label>Team name</label><input id="f-name" placeholder="e.g. payments" maxlength="20" autocomplete="off"><div class="hint">Becomes the namespace <b id="f-prev">team-…</b></div>'
  :'<label>Team</label><select id="f-team">'+TEAMS.map(t=>'<option>'+esc(t)+'</option>').join('')+'</select>';
 const nm=$('f-name');if(nm)nm.oninput=()=>$('f-prev').textContent='team-'+(nm.value.toLowerCase().replace(/[^a-z0-9-]/g,'-').replace(/^team-/,'')||'…');
 $('f-opt').innerHTML=c.options.map(o=>'<option value="'+o.id+'"'+(o.default?' selected':'')+'>'+esc(o.label)+'  —  '+(o.hour?money(o.hour,3)+' / hour':'≈ $0 when idle')+'</option>').join('');
 $('f-opt').disabled=c.options.length<2;optd();
 $('f-gets').innerHTML='<b>Always included (guardrails)</b><ul>'+c.includes.map(i=>'<li>'+esc(i)+'</li>').join('')+'</ul>';
 const used=RES.filter(r=>r.type===c.type&&r.status!=='Deleting'&&(c.type!=='team'||r.deletable)).length;
 const full=used>=LIMITS[c.type];$('m-next').disabled=full;if(full)$('m-err').textContent='Lab limit reached ('+used+' of '+LIMITS[c.type]+'). Delete the existing '+c.title+' first.'}
function optd(){const o=cur().options.find(x=>x.id===$('f-opt').value);$('f-optd').textContent=o?o.detail:''}
$('f-type').onchange=fill;$('f-opt').onchange=optd;
function closeModal(){$('modal').hidden=true}
$('m-cancel').onclick=closeModal;$('modal').onclick=e=>{if(e.target.id==='modal')closeModal()};$('newres').onclick=()=>openCreate();
$('m-next').onclick=()=>{const c=cur(),o=c.options.find(x=>x.id===$('f-opt').value);REQ={type:c.type,region:$('f-region').value,option:o.id};
 if(c.type==='team'){const n=($('f-name').value||'').trim().toLowerCase().replace(/^team-/,'');if(!/^[a-z][a-z0-9-]{1,18}[a-z0-9]$/.test(n)){$('m-err').textContent='Team name: 3-20 lowercase letters, digits or dashes, starting with a letter.';return}REQ.name=n}
 else{REQ.team=($('f-team')||{}).value;if(!REQ.team){$('m-err').textContent='Create a team space first.';return}}
 const rows=[['Resource',c.icon+'  '+c.title],['Cloud',c.cloud],['Region',REQ.region],['Configuration',o.label+' · '+o.detail],[c.type==='team'?'Namespace':'Team',c.type==='team'?'team-'+REQ.name:REQ.team],['Ready in',c.eta]];
 $('r-sum').innerHTML=rows.map(r=>'<tr><td>'+esc(r[0])+'</td><td>'+esc(r[1])+'</td></tr>').join('');
 const h=o.hour;$('r-bill').innerHTML='<table><tr><th>Estimated cost</th><th class="r">per hour</th></tr>'+o.items.map(i=>'<tr><td>'+esc(i.item)+'</td><td class="r">'+(i.hour?money(i.hour,4):'$0')+'</td></tr>').join('')+'<tr class="tot"><td>Total</td><td class="r">'+money(h,4)+'</td></tr></table>'+
  '<div class="big3"><div><span>Per hour</span><b>'+money(h,3)+'</b></div><div><span>Per day</span><b>'+money(h*24,2)+'</b></div><div><span>Per month</span><b>'+money(h*730,2)+'</b></div></div>';
 const now=RES.filter(r=>r.status==='Ready'||r.status==='Creating').reduce((a,r)=>a+r.price_hour,0);
 $('r-fine').innerHTML=(h?'Billed only while it exists. ':'No charge while idle: you pay only for data stored and requests. ')+(c.cloud==='AWS'?'The AWS free tier may cover it. ':'')+'Estimates at list price, excluding taxes and data transfer. Removed automatically when the lab is shut down.<br>Your running cost after this: <b>'+money(now+h,3)+' / hour</b> (now '+money(now,3)+').';
 $('m-err2').textContent='';$('m-ok').disabled=false;$('m-ok').textContent='Confirm & create';step(2)};
$('m-back').onclick=()=>step(1);
$('m-ok').onclick=async()=>{const ok=$('m-ok');ok.disabled=true;ok.textContent='Creating…';
 try{const d=await api('POST','/resources',REQ);closeModal();toast('🚀 '+TYPE[d.type]+' '+d.name+' is being created');refresh()}
 catch(e){$('m-err2').textContent=e.message;ok.disabled=false;ok.textContent='Confirm & create'}};
async function del(type,id,label){if(!confirm('Delete '+TYPE[type]+' "'+label+'"? This cannot be undone.'))return;
 try{await api('DELETE','/resources/'+type+'/'+id);toast('🗑️ Deleting '+label);refresh()}catch(e){toast('⚠️ '+e.message)}}
function toast(t){document.querySelectorAll('.toast').forEach(x=>x.remove());const d=document.createElement('div');d.className='toast';d.textContent=t;document.body.appendChild(d);setTimeout(()=>d.remove(),3500)}document.getElementById('new').onclick=welcome;setBudget(BUDGET);welcome();q.focus();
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


def proxy(handler, method):
    """Forward /ai/api/* to the Pathwright API (self-service), keeping status and JSON body."""
    body = None
    if method in ("POST",):
        body = handler.rfile.read(min(int(handler.headers.get("Content-Length", "0")), 65536))
    req = urllib.request.Request(PLATFORM_API + handler.path[len("/ai"):], data=body, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            status, data = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, data = e.code, e.read()
    except Exception as e:  # noqa: BLE001
        status, data = 502, json.dumps({"error": f"Self-service is not reachable right now ({e})."}).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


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
        if self.path.startswith("/ai/api/"):
            return proxy(self, "GET")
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

    def do_DELETE(self):
        if self.path.startswith("/ai/api/"):
            return proxy(self, "DELETE")
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path.startswith("/ai/api/"):
            return proxy(self, "POST")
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
