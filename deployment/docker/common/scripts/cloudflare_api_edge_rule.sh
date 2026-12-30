#!/bin/bash
# Cloudflare configuration rule: no Browser Integrity Check on machine paths.
#
# Why: Cloudflare's Browser Integrity Check (BIC) refuses requests whose
# User-Agent looks like a script. On scitex.ai it answers Python's built-in
# HTTP client (`User-Agent: Python-urllib/3.x`) with `403 text/plain` and the
# body `error code: 1010`, before the request reaches nginx or Django. An agent
# that calls the API with stdlib code and a valid API key gets a non-JSON 403
# with no hint. requests/httpx/curl/node/Go are let through, so the check is
# no protection for the API; the API has its own authentication, scopes, rate
# limits and problem+json errors.
#
# What: one rule in the zone's `http_config_settings` phase that sets
# `bic: false` for the machine-facing paths only:
#   /api/            the v1 API and hosted MCP (/api/v1/mcp)
#   /signed/         signed download/upload/export URLs the API hands out
#   /docs/api/, /docs/web-api/, /apps/docs/api/, /apps/docs/web-api/
#                    the API reference and catalog.json
#   /llms.txt, /llms-full.txt, /.well-known/
# Browser pages keep the check. Nothing is blocked by this rule; it only stops
# one edge check from refusing requests on these paths.
#
# Usage (prod change: run ONLY inside a release window):
#   cloudflare_api_edge_rule.sh plan      read-only: current rule state + probe
#   cloudflare_api_edge_rule.sh apply     add the rule (idempotent)
#   cloudflare_api_edge_rule.sh verify    probe only, no token needed
#   cloudflare_api_edge_rule.sh rollback  remove the rule (by its description)
#
# Credentials: the purge token in the deploy env file cannot edit rulesets.
# Use a short-lived token with "Zone > Config Rules: Edit" (plan needs only
# Read) on the scitex.ai zone, from the temporary strong-key procedure:
#   CLOUDFLARE_RULES_TOKEN_FILE=/path/to/token-file   (mode 600; preferred)
#   or CLOUDFLARE_RULES_TOKEN in the environment.
#   CLOUDFLARE_ZONE_ID (32 hex) from the environment or the deploy env file.
# The token is passed to curl through a config on stdin, never in argv.
#
# Exit: 0 ok; 1 failure; 2 not configured (nothing attempted).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOCKER_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
ENV_FILE="${CLOUDFLARE_ENV_FILE:-$DOCKER_ROOT/envs/.env.${SCITEX_ENV:-prod}}"
API_BASE="${CLOUDFLARE_API_BASE:-https://api.cloudflare.com/client/v4}"
SITE="${CLOUDFLARE_SITE_URL:-https://scitex.ai}"
PHASE="http_config_settings"
DESCRIPTION="Machine paths (API, signed transfers, API docs, llms.txt): no browser integrity check"
EXPRESSION='(starts_with(http.request.uri.path, "/api/") or starts_with(http.request.uri.path, "/signed/") or starts_with(http.request.uri.path, "/docs/api/") or starts_with(http.request.uri.path, "/docs/web-api/") or starts_with(http.request.uri.path, "/apps/docs/api/") or starts_with(http.request.uri.path, "/apps/docs/web-api/") or starts_with(http.request.uri.path, "/.well-known/") or http.request.uri.path in {"/llms.txt" "/llms-full.txt"})'

read_env_value() {
    local key="$1" line
    line="$(grep -E "^${key}=" "$ENV_FILE" 2>/dev/null | tail -n 1 || true)"
    line="${line#*=}"
    line="${line%$'\r'}"
    if [[ "$line" =~ ^\"(.*)\"$ ]] || [[ "$line" =~ ^\'(.*)\'$ ]]; then
        line="${BASH_REMATCH[1]}"
    fi
    printf '%s' "$line"
}

load_credentials() {
    ZONE_ID="${CLOUDFLARE_ZONE_ID:-}"
    if [ -z "$ZONE_ID" ] && [ -f "$ENV_FILE" ]; then
        ZONE_ID="$(read_env_value CLOUDFLARE_ZONE_ID)"
    fi
    TOKEN="${CLOUDFLARE_RULES_TOKEN:-}"
    if [ -z "$TOKEN" ] && [ -n "${CLOUDFLARE_RULES_TOKEN_FILE:-}" ]; then
        TOKEN="$(tr -d '\r\n' < "$CLOUDFLARE_RULES_TOKEN_FILE")"
    fi
    if [ -z "$ZONE_ID" ] || [ -z "$TOKEN" ]; then
        echo "not configured: need CLOUDFLARE_ZONE_ID and CLOUDFLARE_RULES_TOKEN(_FILE)" >&2
        exit 2
    fi
    if [[ ! "$ZONE_ID" =~ ^[0-9a-f]{32}$ ]]; then
        echo "CLOUDFLARE_ZONE_ID is malformed (length ${#ZONE_ID}; want 32 lowercase hex)" >&2
        exit 1
    fi
}

# cf METHOD PATH [JSON-BODY] -> response body on stdout
cf() {
    local method="$1" path="$2" body="${3:-}"
    local args=(-sS --max-time 30 -K - -X "$method" "${API_BASE}${path}"
        -H "Content-Type: application/json")
    if [ -n "$body" ]; then
        args+=(--data "$body")
    fi
    printf 'header = "Authorization: Bearer %s"\n' "$TOKEN" | curl "${args[@]}"
}

# The phase entrypoint ruleset as JSON, or "{}" when the zone has none yet.
entrypoint() {
    local response
    response="$(cf GET "/zones/${ZONE_ID}/rulesets/phases/${PHASE}/entrypoint")"
    python3 - "$response" <<'PY'
import json, sys
doc = json.loads(sys.argv[1])
if doc.get("success"):
    print(json.dumps(doc["result"]))
elif any(e.get("code") == 10003 for e in doc.get("errors", [])):  # no entrypoint yet
    print("{}")
else:
    sys.stderr.write("Cloudflare error: %s\n" % json.dumps(doc.get("errors")))
    sys.exit(1)
PY
}

# id of our rule in the entrypoint JSON (empty when absent)
rule_id() {
    python3 - "$1" "$DESCRIPTION" <<'PY'
import json, sys
ruleset, description = json.loads(sys.argv[1]), sys.argv[2]
print(next((r["id"] for r in ruleset.get("rules", []) if r.get("description") == description), ""))
PY
}

rule_json() {
    python3 - "$DESCRIPTION" "$EXPRESSION" <<'PY'
import json, sys
print(json.dumps({
    "description": sys.argv[1],
    "expression": sys.argv[2],
    "action": "set_config",
    "action_parameters": {"bic": False},
    "enabled": True,
}))
PY
}

check_success() {
    python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("success") else (sys.stderr.write("Cloudflare error: %s\n" % json.dumps(d.get("errors"))) or 1))'
}

# The probe: Python's stdlib User-Agent must reach the API and get JSON.
verify() {
    local failed=0 path code ctype
    for path in /api/v1/hub/users/me /docs/api/catalog.json; do
        read -r code ctype < <(curl -s -o /dev/null -m 10 -A "Python-urllib/3.12" \
            -w '%{http_code} %{content_type}\n' "${SITE}${path}")
        case "$path:$code:$ctype" in
            /api/*:401:application/problem+json*|/docs/*:200:application/json*)
                echo "PASS ${path} -> ${code} ${ctype}" ;;
            *)
                echo "FAIL ${path} -> ${code} ${ctype} (Python-urllib User-Agent)"
                failed=1 ;;
        esac
    done
    return "$failed"
}

case "${1:-plan}" in
    plan)
        load_credentials
        current="$(entrypoint)"
        existing="$(rule_id "$current")"
        echo "phase ${PHASE}: $(python3 -c 'import json,sys; print(len(json.loads(sys.argv[1]).get("rules", [])))' "$current") rule(s)"
        echo "our rule: ${existing:-absent}"
        verify || true
        ;;
    apply)
        load_credentials
        current="$(entrypoint)"
        if [ -n "$(rule_id "$current")" ]; then
            echo "rule already present; nothing to do"
        elif [ "$current" = "{}" ]; then
            body="$(python3 -c 'import json,sys; print(json.dumps({"rules": [json.loads(sys.argv[1])]}))' "$(rule_json)")"
            cf PUT "/zones/${ZONE_ID}/rulesets/phases/${PHASE}/entrypoint" "$body" | check_success
            echo "created the ${PHASE} entrypoint with the rule"
        else
            ruleset="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["id"])' "$current")"
            cf POST "/zones/${ZONE_ID}/rulesets/${ruleset}/rules" "$(rule_json)" | check_success
            echo "added the rule to ruleset ${ruleset}"
        fi
        verify
        ;;
    verify)
        verify
        ;;
    rollback)
        load_credentials
        current="$(entrypoint)"
        existing="$(rule_id "$current")"
        if [ -z "$existing" ]; then
            echo "rule absent; nothing to roll back"
            exit 0
        fi
        ruleset="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["id"])' "$current")"
        cf DELETE "/zones/${ZONE_ID}/rulesets/${ruleset}/rules/${existing}" | check_success
        echo "removed rule ${existing}"
        ;;
    *)
        echo "usage: $0 plan|apply|verify|rollback" >&2
        exit 1
        ;;
esac
