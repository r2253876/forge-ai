"""Pathwright API — self-service golden paths behind the Pathwright site.

Developers pick a resource, a region and a configuration from fixed lists (the guardrails), see the
estimated cost, confirm, and the platform builds it with secure settings they cannot change.

  Kubernetes  team space   namespace + quota + defaults + Pod Security "restricted" + AI gateway access
  Azure       storage      Storage account (Hot/Cool): Entra ID only, no anonymous access, TLS 1.2
              postgres     PostgreSQL Flexible (B1ms/B2s): private network only, Entra ID only
              vm           Ubuntu 24.04 VM (B-series v2): no public IP, no stored credentials
  AWS         s3           S3 bucket: public access blocked, versioning, encrypted
              dynamodb     DynamoDB table: on-demand or provisioned 5/5
              rds          RDS PostgreSQL (t4g.micro/small): private, encrypted, IAM auth
              ec2          EC2 (t3.micro/small, Amazon Linux 2023): no public IP, no key pair, IMDSv2

Keyless everywhere:
  Azure       the pod's workload identity (Crossplane identity: Contributor on the Crossplane RG only)
  AWS         the pod's Kubernetes token -> STS AssumeRoleWithWebIdentity -> role forge-<mode>-pathwright
  Kubernetes  the pod's service account + RBAC (namespaces only)
Everything is tagged pathwright=true and removed by `lab -> down`. Pure Python standard library.
"""
import base64
import datetime
import hashlib
import hmac
import http.server
import json
import os
import random
import re
import secrets
import ssl
import string
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SUB = os.environ["AZ_SUBSCRIPTION_ID"]
RG = os.environ["AZ_RESOURCE_GROUP"]
PG_SUBNET = os.environ.get("PG_SUBNET_ID", "")
PG_DNS_ZONE = os.environ.get("PG_DNS_ZONE_ID", "")
# Regions developers may pick for Azure VMs (where this subscription gets B-series capacity and quota).
VM_LOCATIONS = [r.strip() for r in os.environ.get("VM_LOCATIONS", "").split(",") if r.strip()]
AWS_ROLE = os.environ.get("AWS_ROLE_ARN", "")
AWS_REGION = os.environ.get("AWS_REGION", "ap-south-1")
AWS_TOKEN_FILE = os.environ.get("AWS_WEB_IDENTITY_TOKEN_FILE", "/var/run/secrets/aws/token")
FORGE_ENV = os.environ.get("FORGE_ENV", "lab")
PORT = int(os.environ.get("PORT", "8080"))
DEFAULT_LIMITS = {"team": 4, "storage": 3, "postgres": 1, "vm": 1, "s3": 3, "dynamodb": 3, "rds": 1, "ec2": 1}
LIMITS = {**DEFAULT_LIMITS, **json.loads(os.environ.get("LIMITS_JSON") or "{}")}
# Estimated list prices, USD per hour while the resource exists, split into what you pay for.
# Storage-type resources bill per GB or request, so they are ~$0 while empty/idle. Free tiers can
# make the AWS ones $0. Override any option's total with PRICES_JSON {"<type>:<option>": 0.05}.
PRICE_OVERRIDES = json.loads(os.environ.get("PRICES_JSON") or "{}")


def opt(oid, label, detail, items, default=False):
    return {"id": oid, "label": label, "detail": detail, "default": default,
            "items": [{"item": i, "hour": h} for i, h in items]}


OPTIONS = {
    "team": [opt("standard", "Standard team space", "2 CPU / 4 GiB requests quota, 20 pods",
                 [("Kubernetes namespace (shared cluster)", 0.0)], True)],
    "storage": [opt("lrs-hot", "Standard LRS · Hot", "Frequent access; $0.02/GB-month stored",
                    [("Storage account (pay per GB stored)", 0.0)], True),
                opt("lrs-cool", "Standard LRS · Cool", "Infrequent access; $0.01/GB-month stored",
                    [("Storage account (pay per GB stored)", 0.0)])],
    "postgres": [opt("B1ms", "Burstable B1ms", "1 vCore, 2 GiB RAM, 32 GB storage",
                     [("Compute B1ms", 0.0207), ("Storage 32 GB", 0.0045)], True),
                 opt("B2s", "Burstable B2s", "2 vCores, 4 GiB RAM, 32 GB storage",
                     [("Compute B2s", 0.0828), ("Storage 32 GB", 0.0045)])],
    "vm": [opt("Standard_B2ats_v2", "B2ats v2", "2 vCPU (burstable), 1 GiB RAM, 30 GB disk",
               [("Compute B2ats_v2", 0.0104), ("OS disk 30 GB (Standard HDD)", 0.0021)], True),
           opt("Standard_B2als_v2", "B2als v2", "2 vCPU (burstable), 4 GiB RAM, 30 GB disk",
               [("Compute B2als_v2", 0.0416), ("OS disk 30 GB (Standard HDD)", 0.0021)]),
           opt("Standard_B2as_v2", "B2as v2", "2 vCPU (burstable), 8 GiB RAM, 30 GB disk",
               [("Compute B2as_v2", 0.0832), ("OS disk 30 GB (Standard HDD)", 0.0021)])],
    "s3": [opt("standard", "S3 Standard", "Versioning on; $0.025/GB-month stored",
               [("Bucket (pay per GB stored and requests)", 0.0)], True)],
    "dynamodb": [opt("on-demand", "On-demand", "Pay per request, no idle cost",
                     [("Table (pay per request)", 0.0)], True),
                 opt("provisioned-5", "Provisioned 5 RCU / 5 WCU", "Fixed capacity (inside the free tier)",
                     [("5 write units", 0.0033), ("5 read units", 0.0007)])],
    "rds": [opt("db.t4g.micro", "db.t4g.micro", "2 vCPU (burstable), 1 GiB RAM, 20 GB gp2",
                [("Instance db.t4g.micro", 0.018), ("Storage 20 GB gp2", 0.0036)], True),
            opt("db.t4g.small", "db.t4g.small", "2 vCPU (burstable), 2 GiB RAM, 20 GB gp2",
                [("Instance db.t4g.small", 0.036), ("Storage 20 GB gp2", 0.0036)])],
    "ec2": [opt("t3.micro", "t3.micro", "2 vCPU (burstable), 1 GiB RAM, 8 GB gp3",
                [("Instance t3.micro", 0.0112), ("Root volume 8 GB gp3", 0.0009)], True),
            opt("t3.small", "t3.small", "2 vCPU (burstable), 2 GiB RAM, 8 GB gp3",
                [("Instance t3.small", 0.0224), ("Root volume 8 GB gp3", 0.0009)])],
}
for _kind, _opts in OPTIONS.items():
    for _o in _opts:
        _o["hour"] = round(PRICE_OVERRIDES.get(f"{_kind}:{_o['id']}", sum(i["hour"] for i in _o["items"])), 4)


def option(kind, oid):
    opts = OPTIONS[kind]
    return next((o for o in opts if o["id"] == oid), None) or next(o for o in opts if o["default"])


def price_for(kind, oid=None):
    return option(kind, oid)["hour"]


CATALOG = [
    {"type": "team", "cloud": "Kubernetes", "title": "Team space", "icon": "🧩", "eta": "~10 seconds",
     "summary": "Kubernetes namespace for a new team, ready for apps.",
     "includes": ["CPU/memory quota and sensible defaults", "Pod Security: restricted",
                  "Access to the AI gateway", "No public load balancers"]},
    {"type": "storage", "cloud": "Azure", "title": "Storage account", "icon": "🗄️", "eta": "~30 seconds",
     "summary": "Azure Blob storage for a team's files and artifacts.",
     "includes": ["Entra ID sign-in only (no keys)", "No anonymous access", "TLS 1.2, encrypted at rest",
                  "Locally redundant (cheapest)"]},
    {"type": "postgres", "cloud": "Azure", "title": "PostgreSQL", "icon": "🐘", "eta": "~6-8 minutes",
     "summary": "Azure Database for PostgreSQL 16 for a team's service.",
     "includes": ["Private network only (no public endpoint)", "Entra ID sign-in only (no passwords)",
                  "7-day backups", "Region of the platform network"]},
    {"type": "vm", "cloud": "Azure", "title": "Virtual machine", "icon": "🖥️", "eta": "~1-2 minutes",
     "summary": "Ubuntu 24.04 VM for a quick experiment.",
     "includes": ["No public IP address", "No stored credentials (manage with Run Command)",
                  "Disk and network card deleted with it", "Private network per region"]},
    {"type": "s3", "cloud": "AWS", "title": "S3 bucket", "icon": "🪣", "eta": "~5 seconds",
     "summary": "Amazon S3 bucket for a team's objects.",
     "includes": ["All public access blocked", "Versioning on", "Encrypted at rest (SSE-S3)",
                  "Bucket owner enforced (no ACLs)"]},
    {"type": "dynamodb", "cloud": "AWS", "title": "DynamoDB table", "icon": "⚡", "eta": "~10 seconds",
     "summary": "Serverless key-value table.",
     "includes": ["Partition key: pk (string)", "Encrypted at rest", "Free tier: 25 GB", "Deleted with the lab"]},
    {"type": "rds", "cloud": "AWS", "title": "RDS PostgreSQL", "icon": "🐘", "eta": "~8-10 minutes",
     "summary": "Amazon RDS for PostgreSQL for a team's service.",
     "includes": ["Not publicly accessible", "Encrypted, IAM database auth", "1-day backups", "Free-tier eligible (micro)"]},
    {"type": "ec2", "cloud": "AWS", "title": "EC2 instance", "icon": "🖥️", "eta": "~1 minute",
     "summary": "Amazon Linux 2023 instance for a quick experiment.",
     "includes": ["No public IP, no SSH key pair", "IMDSv2 required", "Encrypted root volume (default)",
                  "Free-tier eligible (micro)"]},
]


def regions_for(kind):
    if kind == "team":
        return ["this cluster"]
    if kind in ("s3", "dynamodb", "rds", "ec2"):
        return [AWS_REGION]
    if kind == "postgres":
        return [location()]          # must sit in the platform's private network
    if kind == "vm":
        return VM_LOCATIONS or [location()]
    return list(dict.fromkeys([location(), *VM_LOCATIONS]))   # storage: platform region first


def catalog():
    out = []
    for c in CATALOG:
        item = dict(c, options=OPTIONS[c["type"]], available=c["cloud"] != "AWS" or bool(AWS_ROLE))
        item["from_hour"] = min(o["hour"] for o in item["options"])
        if not item["available"]:
            item["unavailable_reason"] = "AWS self-service is not connected on this cluster."
            item["regions"] = []
        else:
            item["regions"] = regions_for(c["type"])
        out.append(item)
    return out


PROTECTED_NS = {"team-demo"}            # created by the baseline chart; never deleted from the site

ARM = "https://management.azure.com"
AUTHORITY = os.environ.get("AZURE_AUTHORITY_HOST", "https://login.microsoftonline.com/").rstrip("/")
K8S = "https://kubernetes.default.svc"
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"


def per_month(h):
    return h * 730



_lock = threading.Lock()
_cache = {}


def log(event, **kw):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **kw}), flush=True)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _http(method, url, body=None, headers=None, ctx=None, raw=False):
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    hdrs = {"Content-Type": "application/json"} if not raw else {}
    req = urllib.request.Request(url, data=data, method=method, headers={**hdrs, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
            content = r.read()
            if raw:
                return r.status, content
            return r.status, (json.loads(content) if content else {})
    except urllib.error.HTTPError as e:
        content = e.read()
        msg = content.decode(errors="replace")[:400] or str(e)
        try:
            err = json.loads(content)
            msg = ((err.get("error") or {}).get("message") if isinstance(err.get("error"), dict) else None) \
                or err.get("message") or err.get("Message") or msg
        except ValueError:
            m = re.search(r"<Message>(.*?)</Message>", msg, re.S)
            msg = m.group(1) if m else msg
        raise ApiError(e.code, msg) from None


# =============================== Azure ===============================
def azure_token():
    with _lock:
        tok = _cache.get("arm")
        if tok and tok["exp"] > time.time() + 300:
            return tok["value"]
        assertion = open(os.environ["AZURE_FEDERATED_TOKEN_FILE"]).read().strip()
        form = urllib.parse.urlencode({
            "client_id": os.environ["AZURE_CLIENT_ID"],
            "scope": "https://management.azure.com/.default",
            "grant_type": "client_credentials",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": assertion,
        }).encode()
        url = f"{AUTHORITY}/{os.environ['AZURE_TENANT_ID']}/oauth2/v2.0/token"
        with urllib.request.urlopen(urllib.request.Request(url, data=form), timeout=20) as r:
            d = json.load(r)
        _cache["arm"] = {"value": d["access_token"], "exp": time.time() + int(d.get("expires_in", 3600))}
        return d["access_token"]


def token_oid():
    part = azure_token().split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["oid"]


def arm(method, path, body=None, api="2023-05-01"):
    sep = "&" if "?" in path else "?"
    return _http(method, f"{ARM}{path}{sep}api-version={api}", body, {"Authorization": f"Bearer {azure_token()}"})[1]


def rg_path():
    return f"/subscriptions/{SUB}/resourceGroups/{RG}"


def location():
    if "loc" not in _cache:
        _cache["loc"] = arm("GET", rg_path(), api="2021-04-01")["location"]
    return _cache["loc"]


# =============================== AWS ===============================
def _aws_creds():
    with _lock:
        c = _cache.get("aws")
        if c and c["exp"] > time.time() + 300:
            return c
        token = open(AWS_TOKEN_FILE).read().strip()
        q = urllib.parse.urlencode({"Action": "AssumeRoleWithWebIdentity", "Version": "2011-06-15",
                                    "RoleArn": AWS_ROLE, "RoleSessionName": "pathwright-api",
                                    "WebIdentityToken": token, "DurationSeconds": "3600"})
        _, body = _http("GET", f"https://sts.{AWS_REGION}.amazonaws.com/?{q}", raw=True)
        x = ET.fromstring(body)
        f = {el.tag.split("}")[1]: el.text for el in x.iter() if el.tag.split("}")[1] in
             ("AccessKeyId", "SecretAccessKey", "SessionToken")}
        c = {"key": f["AccessKeyId"], "secret": f["SecretAccessKey"], "token": f["SessionToken"],
             "exp": time.time() + 3600}
        _cache["aws"] = c
        return c


def _q(s):
    return urllib.parse.quote(str(s), safe="-_.~")


def sigv4_headers(method, service, region, host, path, query, headers, payload, creds, now=None):
    """AWS Signature Version 4 (https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_sigv-create-signed-request.html)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    amz_date, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()
    h = {k.lower(): str(v).strip() for k, v in headers.items()}
    h["host"], h["x-amz-date"] = host, amz_date
    if creds.get("token"):
        h["x-amz-security-token"] = creds["token"]
    if service == "s3":
        h["x-amz-content-sha256"] = payload_hash
    signed = ";".join(sorted(h))
    canonical_query = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(query.items()))
    canonical = "\n".join([method, path, canonical_query, "".join(f"{k}:{h[k]}\n" for k in sorted(h)),
                           signed, payload_hash])
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    k = hmac.new(("AWS4" + creds["secret"]).encode(), day.encode(), hashlib.sha256).digest()
    for part in (region, service, "aws4_request"):
        k = hmac.new(k, part.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    h["authorization"] = f"AWS4-HMAC-SHA256 Credential={creds['key']}/{scope}, SignedHeaders={signed}, Signature={sig}"
    del h["host"]
    return h


def aws_call(method, service, host, path="/", query=None, headers=None, payload=b""):
    query = query or {}
    h = sigv4_headers(method, service, AWS_REGION, host, path, query, headers or {}, payload, _aws_creds())
    qs = "&".join(f"{_q(k)}={_q(v)}" for k, v in sorted(query.items()))
    url = f"https://{host}{path}" + (f"?{qs}" if qs else "")
    return _http(method, url, payload if payload else None, h, raw=True)[1]


def aws_query(service, action, params, version):
    """EC2 / RDS style Query API: form POST, XML reply (namespaces stripped)."""
    form = urllib.parse.urlencode({"Action": action, "Version": version, **params}).encode()
    body = aws_call("POST", service, f"{service}.{AWS_REGION}.amazonaws.com", "/", {},
                    {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"}, form)
    return _strip(ET.fromstring(body))


def aws_json(service, target, body, version):
    data = json.dumps(body).encode()
    out = aws_call("POST", service, f"{service}.{AWS_REGION}.amazonaws.com", "/", {},
                   {"Content-Type": f"application/x-amz-json-{version}", "X-Amz-Target": target}, data)
    return json.loads(out or b"{}")


def _strip(el):
    for e in el.iter():
        if "}" in e.tag:
            e.tag = e.tag.split("}", 1)[1]
    return el


S3_HOST = f"s3.{AWS_REGION}.amazonaws.com"


def s3(method, bucket, sub=None, xml=b""):
    query = {sub: ""} if sub else {}
    headers = {}
    if xml:
        headers["Content-MD5"] = base64.b64encode(hashlib.md5(xml).digest()).decode()  # noqa: S324 - required by S3
        headers["Content-Type"] = "application/xml"
    return aws_call(method, "s3", S3_HOST, f"/{bucket}" if bucket else "/", query, headers, xml)


def tags_kv(team):
    return {"pathwright": "true", "pathwright-team": team, "managed-by": "pathwright",
            "application": "forge", "forge-env": FORGE_ENV}


# =============================== Kubernetes ===============================
def k8s(method, path, body=None):
    token = open(f"{SA_DIR}/token").read().strip()
    ctx = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt")
    return _http(method, f"{K8S}{path}", body, {"Authorization": f"Bearer {token}"}, ctx)[1]


# =============================== helpers ===============================
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,18}[a-z0-9]$")


def slug(s):
    s = re.sub(r"[^a-z0-9-]", "-", (s or "").lower()).strip("-")
    if not NAME_RE.match(s):
        raise ApiError(400, "Use 3-20 characters: lowercase letters, digits and dashes, starting with a letter.")
    return s


def rand(n=4):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def password(n=28, symbols=True):
    pool = string.ascii_letters + string.digits + ("!#%^*-_=+" if symbols else "")
    while True:
        p = "".join(secrets.choice(pool) for _ in range(n))
        if any(c.islower() for c in p) and any(c.isupper() for c in p) and any(c.isdigit() for c in p):
            return p


def teams():
    items = k8s("GET", "/api/v1/namespaces?labelSelector=forge.io%2Ftenant")["items"]
    return sorted(i["metadata"]["name"] for i in items if i["metadata"]["name"].startswith("team-"))


def short(team):
    return re.sub(r"[^a-z0-9]", "", team.removeprefix("team-"))[:10] or "x"


def team_from_name(name):
    m = re.match(r"^pw-([a-z0-9]+)-", name)
    return f"team-{m.group(1)}" if m else "?"


AZ_STATE = {"Succeeded": "Ready", "Failed": "Failed", "Canceled": "Failed", "Deleting": "Deleting"}


# =============================== listing ===============================
def list_kubernetes():
    out = []
    for ns in k8s("GET", "/api/v1/namespaces?labelSelector=forge.io%2Ftenant")["items"]:
        m = ns["metadata"]
        if not m["name"].startswith("team-"):
            continue
        managed = m.get("labels", {}).get("pathwright.io/managed") == "true"
        out.append({"type": "team", "cloud": "Kubernetes", "name": m["name"], "team": m["name"],
                    "status": "Deleting" if ns.get("status", {}).get("phase") == "Terminating" else "Ready",
                    "created": m.get("creationTimestamp", ""), "deletable": managed and m["name"] not in PROTECTED_NS,
                    "detail": "Namespace" + ("" if managed else " (platform default)")})
    return out


def list_azure():
    out = []
    items = arm("GET", f"{rg_path()}/resources?$filter=tagName%20eq%20'pathwright'&$expand=provisioningState,createdTime",
                api="2021-04-01").get("value", [])
    for r in items:
        t = r["type"].lower()
        kind = ("postgres" if "flexibleservers" in t else "storage" if "storageaccounts" in t
                else "vm" if t == "microsoft.compute/virtualmachines" else None)
        if not kind:
            continue
        status = AZ_STATE.get(r.get("provisioningState"), "Creating")
        tg = r.get("tags", {})
        o = option(kind, tg.get("pathwright-option"))
        detail = {"storage": f"{o['label']}, https://{r['name']}.blob.core.windows.net",
                  "postgres": f"{o['label']}, {r['name']}.postgres.database.azure.com (private)",
                  "vm": f"{o['label']}, Ubuntu 24.04, no public IP"}[kind]
        if kind == "postgres" and status == "Ready":
            ensure_pg_admin(r["name"])
        out.append({"type": kind, "cloud": "Azure", "name": r["name"], "id": r["name"], "option": o["id"],
                    "region": r.get("location", ""),
                    "team": r.get("tags", {}).get("pathwright-team", "?"), "status": status,
                    "created": r.get("createdTime", ""), "deletable": True, "detail": detail,
                    "portal": f"https://portal.azure.com/#@/resource{r['id']}"})
    return out


def _iso(ts):
    return datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_aws():
    if not AWS_ROLE:
        return []
    out, console = [], f"https://{AWS_REGION}.console.aws.amazon.com"
    # S3
    x = _strip(ET.fromstring(s3("GET", None)))
    for b in x.iter("Bucket"):
        name = b.findtext("Name")
        if name and name.startswith("pw-"):
            out.append({"type": "s3", "cloud": "AWS", "name": name, "id": name, "team": team_from_name(name),
                        "region": AWS_REGION, "option": "standard",
                        "status": "Ready", "created": b.findtext("CreationDate", ""), "deletable": True,
                        "detail": f"s3://{name} ({AWS_REGION})",
                        "portal": f"https://s3.console.aws.amazon.com/s3/buckets/{name}?region={AWS_REGION}"})
    # DynamoDB
    for name in aws_json("dynamodb", "DynamoDB_20120810.ListTables", {}, "1.0").get("TableNames", []):
        if not name.startswith("pw-"):
            continue
        try:
            t = aws_json("dynamodb", "DynamoDB_20120810.DescribeTable", {"TableName": name}, "1.0")["Table"]
        except ApiError:
            continue
        st = {"ACTIVE": "Ready", "CREATING": "Creating", "DELETING": "Deleting"}.get(t.get("TableStatus"), "Creating")
        mode = "on-demand" if (t.get("BillingModeSummary") or {}).get("BillingMode") == "PAY_PER_REQUEST" else "provisioned-5"
        out.append({"type": "dynamodb", "cloud": "AWS", "name": name, "id": name, "team": team_from_name(name),
                    "status": st, "created": _iso(t.get("CreationDateTime", time.time())), "deletable": True,
                    "region": AWS_REGION, "option": mode, "detail": f"{option('dynamodb', mode)['label']}, key: pk",
                    "portal": f"{console}/dynamodbv2/home?region={AWS_REGION}#table?name={name}"})
    # RDS
    x = aws_query("rds", "DescribeDBInstances", {}, "2014-10-31")
    for db in x.iter("DBInstance"):
        name = db.findtext("DBInstanceIdentifier", "")
        if not name.startswith("pw-"):
            continue
        raw = db.findtext("DBInstanceStatus", "")
        st = ("Ready" if raw == "available" else "Deleting" if raw == "deleting"
              else "Failed" if raw.startswith(("failed", "incompatible", "inaccessible")) else "Creating")
        host = db.findtext("Endpoint/Address") or "endpoint pending"
        cls = db.findtext("DBInstanceClass", "db.t4g.micro")
        out.append({"type": "rds", "cloud": "AWS", "name": name, "id": name, "team": team_from_name(name),
                    "status": st, "created": db.findtext("InstanceCreateTime") or "", "deletable": st != "Deleting",
                    "region": AWS_REGION, "option": cls, "detail": f"{cls}, {host} (private)",
                    "portal": f"{console}/rds/home?region={AWS_REGION}#database:id={name}"})
    # EC2
    x = aws_query("ec2", "DescribeInstances", {
        "Filter.1.Name": "tag:pathwright", "Filter.1.Value.1": "true",
        "Filter.2.Name": "instance-state-name", "Filter.2.Value.1": "pending", "Filter.2.Value.2": "running",
        "Filter.2.Value.3": "stopping", "Filter.2.Value.4": "stopped", "Filter.2.Value.5": "shutting-down"},
        "2016-11-15")
    for i in x.iter("instancesSet"):
        for it in i.findall("item"):
            iid = it.findtext("instanceId")
            tags = {t.findtext("key"): t.findtext("value") for t in it.findall("tagSet/item")}
            raw = it.findtext("instanceState/name", "")
            st = {"running": "Ready", "pending": "Creating", "shutting-down": "Deleting"}.get(raw, raw.capitalize())
            out.append({"type": "ec2", "cloud": "AWS", "name": tags.get("Name", iid), "id": iid,
                        "team": tags.get("pathwright-team", "?"), "status": st, "created": it.findtext("launchTime", ""),
                        "deletable": st != "Deleting",
                        "region": AWS_REGION, "option": it.findtext("instanceType", "t3.micro"),
                        "detail": f"{iid}, {it.findtext('instanceType')}, private IP {it.findtext('privateIpAddress') or '-'}",
                        "portal": f"{console}/ec2/home?region={AWS_REGION}#InstanceDetails:instanceId={iid}"})
    return out


def _hours_since(ts):
    try:
        t = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return max(0.0, (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 3600)
    except (ValueError, AttributeError):
        return 0.0


def list_resources(fresh=False):
    with _lock:
        c = _cache.get("list")
        if c and not fresh and c["t"] > time.time() - 4:
            return c["value"]
    out, warnings = [], []
    for label, fn in (("Kubernetes", list_kubernetes), ("Azure", list_azure), ("AWS", list_aws)):
        try:
            out += fn()
        except Exception as e:  # noqa: BLE001 - one cloud failing must not hide the others
            warnings.append(f"{label}: {getattr(e, 'message', str(e))[:200]}")
            log("list_error", cloud=label, error=str(e)[:300])
    for r in out:
        r["price_hour"] = price_for(r["type"], r.get("option"))
        r["cost_so_far"] = round(r["price_hour"] * _hours_since(r.get("created", "")), 4) \
            if r["status"] in ("Ready", "Creating", "Deleting") else 0.0
    order = {k: i for i, k in enumerate(OPTIONS)}
    out.sort(key=lambda x: (order.get(x["type"], 99), x.get("created", "")))
    running = [r for r in out if r["status"] in ("Ready", "Creating")]
    value = {"resources": out, "warnings": warnings, "totals": {
        "per_hour": round(sum(r["price_hour"] for r in running), 4),
        "per_month": round(per_month(sum(r["price_hour"] for r in running)), 2),
        "so_far": round(sum(r["cost_so_far"] for r in out), 4)}}
    with _lock:
        _cache["list"] = {"t": time.time(), "value": value}
    return value


_admins_done = set()


def ensure_pg_admin(server):
    """Make our own identity the Entra admin once the server is ready, so it can grant teams access later."""
    if server in _admins_done:
        return
    try:
        oid = token_oid()
        arm("PUT", f"{rg_path()}/providers/Microsoft.DBforPostgreSQL/flexibleServers/{server}/administrators/{oid}",
            {"properties": {"principalType": "ServicePrincipal", "principalName": "pathwright-api",
                            "tenantId": os.environ["AZURE_TENANT_ID"]}}, api="2024-08-01")
        _admins_done.add(server)
        log("pg_admin_set", server=server)
    except ApiError as e:
        log("pg_admin_pending", server=server, error=e.message[:200])


# =============================== create ===============================
def create(req):
    kind = req.get("type")
    if kind not in LIMITS:
        raise ApiError(400, "Unknown resource type.")
    item = next(c for c in catalog() if c["type"] == kind)
    if not item["available"]:
        raise ApiError(400, item["unavailable_reason"])
    oid = req.get("option") or option(kind, None)["id"]
    if oid not in {o["id"] for o in OPTIONS[kind]}:
        raise ApiError(400, "Pick one of the offered configurations.")
    region = req.get("region") or item["regions"][0]
    if region not in item["regions"]:
        raise ApiError(400, f"{item['title']} can be created in: {', '.join(item['regions'])}.")
    current = list_resources(fresh=True)["resources"]
    used = sum(1 for r in current if r["type"] == kind and r["status"] != "Deleting" and (kind != "team" or r["deletable"]))
    if used >= LIMITS[kind]:
        raise ApiError(409, f"Limit reached: this lab allows {LIMITS[kind]} {item['title']} at a time. Delete one first.")

    if kind == "team":
        name = "team-" + slug(req.get("name", "")).removeprefix("team-")
        if name in teams():
            raise ApiError(409, f"Team space {name} already exists. Pick another name.")
        k8s("POST", "/api/v1/namespaces", {"apiVersion": "v1", "kind": "Namespace", "metadata": {
            "name": name, "labels": {"forge.io/tenant": name, "forge.io/owner": name, "pathwright.io/managed": "true",
                                     "pod-security.kubernetes.io/enforce": "restricted",
                                     "pod-security.kubernetes.io/warn": "restricted"}}})
        k8s("POST", f"/api/v1/namespaces/{name}/resourcequotas", {"apiVersion": "v1", "kind": "ResourceQuota",
            "metadata": {"name": "tenant-quota"}, "spec": {"hard": {
                "requests.cpu": "2", "requests.memory": "4Gi", "limits.memory": "8Gi", "pods": "20",
                "services.loadbalancers": "0"}}})
        k8s("POST", f"/api/v1/namespaces/{name}/limitranges", {"apiVersion": "v1", "kind": "LimitRange",
            "metadata": {"name": "tenant-defaults"}, "spec": {"limits": [{"type": "Container",
                "default": {"memory": "256Mi"}, "defaultRequest": {"cpu": "50m", "memory": "64Mi"}}]}})
        return _done(kind, name, name)

    team = req.get("team", "")
    if team not in teams():
        raise ApiError(400, "Pick an existing team space.")
    s, tags = short(team), {**tags_kv(team), "pathwright-option": oid}
    name = {"storage": f"pw{s}{rand(6)}"[:24], "postgres": f"pw-{s}-{rand(5)}", "vm": f"pw-{s}-{rand(4)}",
            "s3": f"pw-{s}-{rand(8)}", "dynamodb": f"pw-{s}-{rand(5)}", "rds": f"pw-{s}-{rand(5)}",
            "ec2": f"pw-{s}-{rand(4)}"}[kind]
    {"storage": create_storage, "postgres": create_postgres, "vm": create_vm, "s3": create_s3,
     "dynamodb": create_dynamodb, "rds": create_rds, "ec2": create_ec2}[kind](name, tags, region, oid)
    return _done(kind, name, team, region, oid)


def _done(kind, name, team, region="", oid=""):
    with _lock:
        _cache.pop("list", None)
    log("created", type=kind, name=name, team=team, region=region, option=oid, est_hour=price_for(kind, oid or None))
    return {"type": kind, "name": name}


def create_storage(name, tags, region, opt_id):
    arm("PUT", f"{rg_path()}/providers/Microsoft.Storage/storageAccounts/{name}", {
        "location": region, "kind": "StorageV2", "sku": {"name": "Standard_LRS"}, "tags": tags,
        "properties": {"minimumTlsVersion": "TLS1_2", "allowBlobPublicAccess": False, "allowSharedKeyAccess": False,
                       "supportsHttpsTrafficOnly": True, "defaultToOAuthAuthentication": True,
                       "accessTier": "Cool" if opt_id == "lrs-cool" else "Hot"}})


def create_postgres(name, tags, region, opt_id):
    if not (PG_SUBNET and PG_DNS_ZONE):
        raise ApiError(500, "The private network for databases is not configured on this cluster.")
    arm("PUT", f"{rg_path()}/providers/Microsoft.DBforPostgreSQL/flexibleServers/{name}", {
        "location": region, "tags": tags, "sku": {"name": f"Standard_{opt_id}", "tier": "Burstable"},
        "properties": {"version": "16", "createMode": "Default",
                       "storage": {"storageSizeGB": 32, "autoGrow": "Disabled"},
                       "backup": {"backupRetentionDays": 7, "geoRedundantBackup": "Disabled"},
                       "highAvailability": {"mode": "Disabled"},
                       "network": {"delegatedSubnetResourceId": PG_SUBNET, "privateDnsZoneArmResourceId": PG_DNS_ZONE,
                                   "publicNetworkAccess": "Disabled"},
                       "authConfig": {"activeDirectoryAuth": "Enabled", "passwordAuth": "Disabled",
                                      "tenantId": os.environ["AZURE_TENANT_ID"]}}}, api="2024-08-01")


def create_vm(name, tags, region, opt_id):
    loc, size = region, opt_id
    infra = {k: v for k, v in tags.items() if k != "pathwright"} | {"pathwright-infra": "true"}
    net = f"{rg_path()}/providers/Microsoft.Network/virtualNetworks/vnet-pw-vms-{loc}"
    try:
        vnet = arm("GET", net, api="2024-05-01")
    except ApiError as e:
        if e.status != 404:
            raise
        vnet = arm("PUT", net, {"location": loc, "tags": infra, "properties": {
            "addressSpace": {"addressPrefixes": ["10.250.0.0/24"]},
            "subnets": [{"name": "vms", "properties": {"addressPrefix": "10.250.0.0/24"}}]}}, api="2024-05-01")
    for _ in range(20):   # wait for the network (usually a few seconds)
        if vnet.get("properties", {}).get("provisioningState") == "Succeeded":
            break
        time.sleep(2)
        vnet = arm("GET", net, api="2024-05-01")
    nic = f"{rg_path()}/providers/Microsoft.Network/networkInterfaces/{name}-nic"
    arm("PUT", nic, {"location": loc, "tags": infra, "properties": {"ipConfigurations": [{
        "name": "ipconfig1", "properties": {"subnet": {"id": f"{net}/subnets/vms"},
                                            "privateIPAllocationMethod": "Dynamic"}}]}}, api="2024-05-01")
    try:
        _put_vm(name, loc, size, tags, nic)
    except ApiError:
        try:   # don't leave the network card behind when Azure refuses the VM (capacity, quota, ...)
            arm("DELETE", nic, api="2024-05-01")
        except ApiError:
            pass
        raise


def _put_vm(name, loc, size, tags, nic):
    arm("PUT", f"{rg_path()}/providers/Microsoft.Compute/virtualMachines/{name}", {
        "location": loc, "tags": tags, "properties": {
            "hardwareProfile": {"vmSize": size},
            "storageProfile": {"imageReference": {"publisher": "Canonical", "offer": "ubuntu-24_04-lts",
                                                  "sku": "server", "version": "latest"},
                               "osDisk": {"createOption": "FromImage", "deleteOption": "Delete", "diskSizeGB": 30,
                                          "managedDisk": {"storageAccountType": "Standard_LRS"}}},
            # Random password that is never stored or shown: nobody can sign in; use Run Command.
            "osProfile": {"computerName": name, "adminUsername": "pathwright", "adminPassword": password(),
                          "linuxConfiguration": {"disablePasswordAuthentication": False, "provisionVMAgent": True}},
            "networkProfile": {"networkInterfaces": [{"id": nic, "properties": {"primary": True,
                                                                                "deleteOption": "Delete"}}]},
            "diagnosticsProfile": {"bootDiagnostics": {"enabled": True}}}}, api="2024-07-01")


def create_s3(name, tags, region, opt_id):
    s3("PUT", name, xml=(f'<CreateBucketConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                         f"<LocationConstraint>{AWS_REGION}</LocationConstraint></CreateBucketConfiguration>").encode()
       if AWS_REGION != "us-east-1" else b"")
    s3("PUT", name, "publicAccessBlock", b'<PublicAccessBlockConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
       b"<BlockPublicAcls>true</BlockPublicAcls><IgnorePublicAcls>true</IgnorePublicAcls>"
       b"<BlockPublicPolicy>true</BlockPublicPolicy><RestrictPublicBuckets>true</RestrictPublicBuckets>"
       b"</PublicAccessBlockConfiguration>")
    s3("PUT", name, "versioning", b'<VersioningConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
       b"<Status>Enabled</Status></VersioningConfiguration>")
    tagxml = "".join(f"<Tag><Key>{k}</Key><Value>{v}</Value></Tag>" for k, v in tags.items())
    s3("PUT", name, "tagging", f"<Tagging><TagSet>{tagxml}</TagSet></Tagging>".encode())


def create_dynamodb(name, tags, region, opt_id):
    capacity = ({"BillingMode": "PROVISIONED", "ProvisionedThroughput": {"ReadCapacityUnits": 5, "WriteCapacityUnits": 5}}
                if opt_id == "provisioned-5" else {"BillingMode": "PAY_PER_REQUEST"})
    aws_json("dynamodb", "DynamoDB_20120810.CreateTable", {
        "TableName": name, **capacity,
        "AttributeDefinitions": [{"AttributeName": "pk", "AttributeType": "S"}],
        "KeySchema": [{"AttributeName": "pk", "KeyType": "HASH"}],
        "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}, "1.0")


def _tag_params(tags, prefix):
    out = {}
    for i, (k, v) in enumerate(tags.items(), 1):
        out[f"{prefix}.{i}.Key"], out[f"{prefix}.{i}.Value"] = k, v
    return out


def create_rds(name, tags, region, opt_id):
    aws_query("rds", "CreateDBInstance", {
        "DBInstanceIdentifier": name, "DBInstanceClass": opt_id, "Engine": "postgres",
        "AllocatedStorage": "20", "StorageType": "gp2", "StorageEncrypted": "true",
        # Random master password that is never stored or shown; apps use IAM database auth.
        "MasterUsername": "pathwright", "MasterUserPassword": password(30, symbols=False),
        "EnableIAMDatabaseAuthentication": "true", "PubliclyAccessible": "false", "MultiAZ": "false",
        "BackupRetentionPeriod": "1", "DeletionProtection": "false", "AutoMinorVersionUpgrade": "true",
        **_tag_params(tags, "Tags.member")}, "2014-10-31")


def create_ec2(name, tags, region, opt_id):
    ami = aws_json("ssm", "AmazonSSM.GetParameter",
                   {"Name": "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"}, "1.1")
    tags = {**tags, "Name": name}
    params = {"ImageId": ami["Parameter"]["Value"], "InstanceType": opt_id, "MinCount": "1", "MaxCount": "1",
              "MetadataOptions.HttpTokens": "required", "MetadataOptions.HttpEndpoint": "enabled",
              "NetworkInterface.1.DeviceIndex": "0", "NetworkInterface.1.AssociatePublicIpAddress": "false",
              "TagSpecification.1.ResourceType": "instance", "TagSpecification.2.ResourceType": "volume"}
    for n in (1, 2):
        for i, (k, v) in enumerate(tags.items(), 1):
            params[f"TagSpecification.{n}.Tag.{i}.Key"], params[f"TagSpecification.{n}.Tag.{i}.Value"] = k, v
    aws_query("ec2", "RunInstances", params, "2016-11-15")


# =============================== delete ===============================
AZ_TYPES = {"storage": ("Microsoft.Storage/storageAccounts", "2023-05-01"),
            "postgres": ("Microsoft.DBforPostgreSQL/flexibleServers", "2024-08-01"),
            "vm": ("Microsoft.Compute/virtualMachines", "2024-07-01")}


def delete(kind, name):
    if kind == "team":
        ns = k8s("GET", f"/api/v1/namespaces/{name}")
        if ns["metadata"].get("labels", {}).get("pathwright.io/managed") != "true" or name in PROTECTED_NS:
            raise ApiError(403, "This team space is managed by the platform and cannot be deleted here.")
        k8s("DELETE", f"/api/v1/namespaces/{name}")
    elif kind in AZ_TYPES:
        prov, api = AZ_TYPES[kind]
        path = f"{rg_path()}/providers/{prov}/{name}"
        if arm("GET", path, api=api).get("tags", {}).get("pathwright") != "true":
            raise ApiError(403, "Only resources created by Pathwright can be deleted here.")
        arm("DELETE", path, api=api)
    elif kind in ("s3", "dynamodb", "rds") and not name.startswith("pw-"):
        raise ApiError(403, "Only resources created by Pathwright can be deleted here.")
    elif kind == "s3":
        s3("DELETE", name)
    elif kind == "dynamodb":
        aws_json("dynamodb", "DynamoDB_20120810.DeleteTable", {"TableName": name}, "1.0")
    elif kind == "rds":
        aws_query("rds", "DeleteDBInstance", {"DBInstanceIdentifier": name, "SkipFinalSnapshot": "true",
                                              "DeleteAutomatedBackups": "true"}, "2014-10-31")
    elif kind == "ec2":
        # IAM only lets this role terminate instances tagged pathwright=true.
        aws_query("ec2", "TerminateInstances", {"InstanceId.1": name}, "2016-11-15")
    else:
        raise ApiError(400, "Unknown resource type.")
    with _lock:
        _cache.pop("list", None)
    log("deleted", type=kind, name=name)


# =============================== HTTP ===============================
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

    def _run(self, fn):
        try:
            return self._json(200, fn())
        except ApiError as e:
            log("error", path=self.path, status=e.status, error=e.message[:300])
            return self._json(e.status if 400 <= e.status < 600 else 502, {"error": e.message})
        except Exception as e:  # noqa: BLE001 - report anything else as a gateway error
            log("error", path=self.path, error=str(e)[:300])
            return self._json(502, {"error": f"Platform API error: {e}"})

    def do_GET(self):
        if self.path == "/healthz":
            return self._json(200, {"status": "ok"})
        if self.path == "/api/catalog":
            return self._run(lambda: {"catalog": catalog(), "limits": LIMITS})
        if self.path == "/api/teams":
            return self._run(lambda: {"teams": teams()})
        if self.path == "/api/resources":
            return self._run(list_resources)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/resources":
            return self._json(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        except ValueError:
            return self._json(400, {"error": "send JSON"})
        return self._run(lambda: create(req))

    def do_DELETE(self):
        m = re.match(r"^/api/resources/(team|storage|postgres|vm|s3|dynamodb|rds|ec2)/([a-z0-9-]{3,63})$", self.path)
        if not m:
            return self._json(404, {"error": "not found"})
        return self._run(lambda: (delete(m.group(1), m.group(2)), {"deleted": m.group(2)})[1])


if __name__ == "__main__":
    log("start", resource_group=RG, aws=bool(AWS_ROLE), limits=LIMITS)
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
