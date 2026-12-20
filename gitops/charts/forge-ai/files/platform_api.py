"""Pathwright API — self-service golden paths behind the Pathwright site.

Creates, lists and deletes three things, each with fixed, safe settings (developers pick a team and a
name, never sizes or network settings):
  * team space   Kubernetes namespace + quota + defaults + Pod Security "restricted" + AI gateway access
  * storage      Azure Storage account: private blobs, Entra ID only (shared keys off), TLS 1.2
  * postgres     Azure Database for PostgreSQL Flexible, Burstable B1ms, private network only, Entra ID only

Keyless: Azure calls use the pod's workload identity (the Crossplane identity Terraform made, which may
only touch the Crossplane resource group); Kubernetes calls use the pod's service account and RBAC.
Everything Azure-side lands in that resource group, so `lab -> down` removes it.
Pure Python standard library.
"""
import base64
import http.server
import json
import os
import random
import re
import ssl
import string
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SUB = os.environ["AZ_SUBSCRIPTION_ID"]
RG = os.environ["AZ_RESOURCE_GROUP"]
PG_SUBNET = os.environ.get("PG_SUBNET_ID", "")
PG_DNS_ZONE = os.environ.get("PG_DNS_ZONE_ID", "")
PORT = int(os.environ.get("PORT", "8080"))
LIMITS = {"team": int(os.environ.get("MAX_TEAM_SPACES", "4")),
          "storage": int(os.environ.get("MAX_STORAGE", "3")),
          "postgres": int(os.environ.get("MAX_POSTGRES", "1"))}
PROTECTED_NS = {"team-demo"}            # created by the baseline chart; never deleted from the site

ARM = "https://management.azure.com"
AUTHORITY = os.environ.get("AZURE_AUTHORITY_HOST", "https://login.microsoftonline.com/").rstrip("/")
K8S = "https://kubernetes.default.svc"
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"

CATALOG = [
    {"type": "team", "title": "Team space", "icon": "🧩", "cost": "Free", "eta": "~10 seconds",
     "summary": "Kubernetes namespace for a new team, ready for apps.",
     "includes": ["CPU/memory quota and sensible defaults", "Pod Security: restricted",
                  "Access to the AI gateway", "No public load balancers"]},
    {"type": "storage", "title": "Storage account", "icon": "🗄️", "cost": "≈ $0 while empty", "eta": "~30 seconds",
     "summary": "Azure Blob storage for a team's files and artifacts.",
     "includes": ["Entra ID sign-in only (no keys)", "No anonymous access", "TLS 1.2, encrypted at rest",
                  "Locally redundant (cheapest)"]},
    {"type": "postgres", "title": "PostgreSQL database", "icon": "🐘", "cost": "≈ $0.02 / hour", "eta": "~6-8 minutes",
     "summary": "Managed PostgreSQL 16 for a team's service.",
     "includes": ["Burstable B1ms, 32 GB", "Private network only (no public endpoint)",
                  "Entra ID sign-in only (no passwords)", "7-day backups"]},
]

_lock = threading.Lock()
_cache = {}


def log(event, **kw):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **kw}), flush=True)


# ---------------- Azure (workload identity -> Entra token -> ARM) ----------------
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
    """Object ID of our own identity (from the token), used as the Postgres Entra admin."""
    part = azure_token().split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["oid"]


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _http(method, url, body=None, headers=None, ctx=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            err = json.loads(raw)
            msg = (err.get("error") or {}).get("message") or err.get("message") or raw.decode()[:300]
        except ValueError:
            msg = raw.decode(errors="replace")[:300] or str(e)
        raise ApiError(e.code, msg) from None


def arm(method, path, body=None, api="2023-05-01"):
    sep = "&" if "?" in path else "?"
    return _http(method, f"{ARM}{path}{sep}api-version={api}", body, {"Authorization": f"Bearer {azure_token()}"})[1]


def rg_path():
    return f"/subscriptions/{SUB}/resourceGroups/{RG}"


def location():
    if "loc" not in _cache:
        _cache["loc"] = arm("GET", rg_path(), api="2021-04-01")["location"]
    return _cache["loc"]


# ---------------- Kubernetes (service account + RBAC) ----------------
def k8s(method, path, body=None, patch=False):
    token = open(f"{SA_DIR}/token").read().strip()
    ctx = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt")
    hdr = {"Authorization": f"Bearer {token}"}
    if patch:
        hdr["Content-Type"] = "application/merge-patch+json"
    return _http(method, f"{K8S}{path}", body, hdr, ctx)[1]


# ---------------- helpers ----------------
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,18}[a-z0-9]$")


def slug(s):
    s = re.sub(r"[^a-z0-9-]", "-", (s or "").lower()).strip("-")
    if not NAME_RE.match(s):
        raise ApiError(400, "Use 3-20 characters: lowercase letters, digits and dashes, starting with a letter.")
    return s


def rand(n=4):
    return "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(n))


def teams():
    items = k8s("GET", "/api/v1/namespaces?labelSelector=forge.io%2Ftenant")["items"]
    return sorted(i["metadata"]["name"] for i in items if i["metadata"]["name"].startswith("team-"))


STATE = {"Succeeded": "Ready", "Failed": "Failed", "Canceled": "Failed", "Deleting": "Deleting"}


def list_resources():
    out = []
    for ns in k8s("GET", "/api/v1/namespaces?labelSelector=forge.io%2Ftenant")["items"]:
        m = ns["metadata"]
        if not m["name"].startswith("team-"):
            continue
        managed = m.get("labels", {}).get("pathwright.io/managed") == "true"
        out.append({"type": "team", "name": m["name"], "team": m["name"],
                    "status": "Deleting" if ns.get("status", {}).get("phase") == "Terminating" else "Ready",
                    "created": m.get("creationTimestamp", ""), "deletable": managed and m["name"] not in PROTECTED_NS,
                    "detail": "Kubernetes namespace" + ("" if managed else " (platform default)")})
    items = arm("GET", f"{rg_path()}/resources?$filter=tagName%20eq%20'pathwright'&$expand=provisioningState,createdTime",
                api="2021-04-01").get("value", [])
    for r in items:
        kind = "postgres" if "flexibleServers" in r["type"] else "storage" if "storageAccounts" in r["type"] else None
        if not kind:
            continue
        status = STATE.get(r.get("provisioningState"), "Creating")
        detail = ("Blob endpoint: https://%s.blob.core.windows.net" % r["name"] if kind == "storage"
                  else "Host: %s.postgres.database.azure.com (private)" % r["name"])
        if kind == "postgres" and status == "Ready":
            ensure_pg_admin(r["name"])
        out.append({"type": kind, "name": r["name"], "team": r.get("tags", {}).get("pathwright-team", "?"),
                    "status": status, "created": r.get("createdTime", ""), "deletable": True, "detail": detail,
                    "portal": f"https://portal.azure.com/#@/resource{r['id']}"})
    order = {"team": 0, "storage": 1, "postgres": 2}
    return sorted(out, key=lambda x: (order[x["type"]], x["created"]))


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


def count(kind, current):
    return sum(1 for r in current if r["type"] == kind and (kind != "team" or r["deletable"]))


def create(req):
    kind = req.get("type")
    if kind not in LIMITS:
        raise ApiError(400, "Unknown resource type.")
    current = list_resources()
    if count(kind, current) >= LIMITS[kind]:
        raise ApiError(409, f"Limit reached: this lab allows {LIMITS[kind]} of these at a time. Delete one first.")
    tags = {"pathwright": "true", "managed-by": "pathwright", "application": "forge"}

    if kind == "team":
        name = "team-" + slug(req.get("name", "")).removeprefix("team-")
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
        log("created", type=kind, name=name)
        return {"type": kind, "name": name}

    team = req.get("team", "")
    if team not in teams():
        raise ApiError(400, "Pick an existing team space.")
    tags["pathwright-team"] = team
    short = re.sub(r"[^a-z0-9]", "", team.removeprefix("team-"))[:10]

    if kind == "storage":
        name = f"pw{short}{rand(6)}"[:24]
        arm("PUT", f"{rg_path()}/providers/Microsoft.Storage/storageAccounts/{name}", {
            "location": location(), "kind": "StorageV2", "sku": {"name": "Standard_LRS"}, "tags": tags,
            "properties": {"minimumTlsVersion": "TLS1_2", "allowBlobPublicAccess": False,
                           "allowSharedKeyAccess": False, "supportsHttpsTrafficOnly": True,
                           "defaultToOAuthAuthentication": True, "accessTier": "Hot"}})
    else:
        if not (PG_SUBNET and PG_DNS_ZONE):
            raise ApiError(500, "The private network for databases is not configured on this cluster.")
        name = f"pw-{short}-{rand(5)}"
        arm("PUT", f"{rg_path()}/providers/Microsoft.DBforPostgreSQL/flexibleServers/{name}", {
            "location": location(), "tags": tags, "sku": {"name": "Standard_B1ms", "tier": "Burstable"},
            "properties": {"version": "16", "createMode": "Default",
                           "storage": {"storageSizeGB": 32, "autoGrow": "Disabled"},
                           "backup": {"backupRetentionDays": 7, "geoRedundantBackup": "Disabled"},
                           "highAvailability": {"mode": "Disabled"},
                           "network": {"delegatedSubnetResourceId": PG_SUBNET,
                                       "privateDnsZoneArmResourceId": PG_DNS_ZONE,
                                       "publicNetworkAccess": "Disabled"},
                           "authConfig": {"activeDirectoryAuth": "Enabled", "passwordAuth": "Disabled",
                                          "tenantId": os.environ["AZURE_TENANT_ID"]}}}, api="2024-08-01")
    log("created", type=kind, name=name, team=team)
    return {"type": kind, "name": name}


def delete(kind, name):
    if kind == "team":
        ns = k8s("GET", f"/api/v1/namespaces/{name}")
        if ns["metadata"].get("labels", {}).get("pathwright.io/managed") != "true" or name in PROTECTED_NS:
            raise ApiError(403, "This team space is managed by the platform and cannot be deleted here.")
        k8s("DELETE", f"/api/v1/namespaces/{name}")
    elif kind in ("storage", "postgres"):
        prov = ("Microsoft.Storage/storageAccounts", "2023-05-01") if kind == "storage" else \
               ("Microsoft.DBforPostgreSQL/flexibleServers", "2024-08-01")
        path = f"{rg_path()}/providers/{prov[0]}/{name}"
        if arm("GET", path, api=prov[1]).get("tags", {}).get("pathwright") != "true":
            raise ApiError(403, "Only resources created by Pathwright can be deleted here.")
        arm("DELETE", path, api=prov[1])
    else:
        raise ApiError(400, "Unknown resource type.")
    log("deleted", type=kind, name=name)


# ---------------- HTTP ----------------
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
            return self._run(lambda: {"catalog": CATALOG, "limits": LIMITS})
        if self.path == "/api/teams":
            return self._run(lambda: {"teams": teams()})
        if self.path == "/api/resources":
            return self._run(lambda: {"resources": list_resources()})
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
        m = re.match(r"^/api/resources/(team|storage|postgres)/([a-z0-9-]{3,63})$", self.path)
        if not m:
            return self._json(404, {"error": "not found"})
        return self._run(lambda: (delete(m.group(1), m.group(2)), {"deleted": m.group(2)})[1])


if __name__ == "__main__":
    log("start", resource_group=RG, limits=LIMITS)
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
