#!/usr/bin/env bash
# Smoke test of a running GLOW server, from the outside, the way the web app uses it.
#
#   scripts/smoke_test.sh https://glow.grosu-development.com
#   scripts/smoke_test.sh http://127.0.0.1:8000
#
# Needs bash, curl and python3 only (ffmpeg is used when present). Every step prints PASS or FAIL with the HTTP code
# and, on an error, the API's `code` and `detail`. Exits 1 if any step failed.
#
# It signs up a throwaway fan account (smoke+<timestamp>@smoke.glow.test, a random password that is never printed) and
# uploads a 4-second test pattern with a 440 Hz tone (no people). The server keeps both, but as test data: an address
# on smoke.glow.test is a test account (glow/users.py), so its clip never goes to staff, never unlocks perks and never
# counts for ECHO. Each run makes a new account. scripts/deploy.sh runs it after every deploy.
set -uo pipefail

if [ $# -ne 1 ]; then
    echo "usage: $0 <base url>   e.g. $0 https://glow.grosu-development.com" >&2
    exit 2
fi
BASE=${1%/}
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
JAR=$WORK/cookies
BODY=$WORK/body
RUN_TIMEOUT_S=120
FAILED=0
CODE=000

# call METHOD PATH [curl options...]: the answer's body goes to $BODY, its HTTP status to $CODE (000: no answer)
call() {
    local method=$1 path=$2
    shift 2
    : >"$BODY"
    CODE=$(curl -sS -o "$BODY" -w '%{http_code}' -b "$JAR" -c "$JAR" --max-time 60 -X "$method" "$@" \
        "$BASE$path" 2>"$WORK/curl_err") || true
    [ -n "$CODE" ] || CODE=000
}

# json PYTHON_EXPRESSION: evaluates it with `b` = the last answer's JSON body ({} if it is not JSON)
json() {
    python3 - "$BODY" "$1" <<'PY'
import json, sys
try:
    b = json.load(open(sys.argv[1]))
except Exception:
    b = {}
out = eval(sys.argv[2], {"b": b})
if out is not None and out != "":
    print(out)
PY
}

# why: the API error's code and detail, or what curl said when nothing answered
why() {
    if [ "$CODE" = 000 ]; then
        echo "no answer: $(head -c 300 "$WORK/curl_err")"
    else
        json "' '.join(x for x in [b.get('code', ''), b.get('detail', '')] if x) if isinstance(b, dict) else ''" \
            | head -c 400
    fi
}

pass() { printf 'PASS  %-10s %s  %s\n' "$1" "$CODE" "$2"; }
fail() { printf 'FAIL  %-10s %s  %s\n' "$1" "$CODE" "$2"; FAILED=1; }
skip() { printf 'SKIP  %-10s ---  %s\n' "$1" "$2"; FAILED=1; }
note() { printf '      %s\n' "$1"; }

echo "GLOW smoke test of $BASE ($(date -u +%Y-%m-%dT%H:%M:%SZ))"

# 1. /health: the doctor's checks; WARN and ERROR are listed, only ERROR makes it fail (like python -m glow.doctor)
call GET /health
if [ "$CODE" = 200 ]; then
    if [ "$(json "b.get('ok')")" = True ]; then pass health "ok"; else fail health "ok: false"; fi
    json "'\n'.join(f\"{c['status']:<5} {c['name']}: {c['detail']}\" for c in b.get('checks', []) if c['status'] != 'OK')" \
        | while IFS= read -r line; do note "$line"; done
else
    fail health "$(why)"
fi

# 2. /api/festivals: is there any event a fan can upload to?
call GET /api/festivals
if [ "$CODE" = 200 ]; then
    pass festivals "$(json "', '.join(f\"{e['id']}: {e['reference']}\" for f in b.get('festivals', []) for e in f['events']) or 'no events'")"
    if [ "$(json "any(e['reference'] == 'ready' for f in b.get('festivals', []) for e in f['events'])")" = True ]; then
        note "an event has a ready reference: uploads can work"
    else
        note "no event has a ready reference: uploads need GLOW_DEMO_NO_REFERENCE=1, else 409 no_reference"
    fi
else
    fail festivals "$(why)"
fi

# 3. sign up a throwaway fan with the current terms version
call GET /api/terms
TERMS_VERSION=""
if [ "$CODE" = 200 ]; then
    TERMS_VERSION=$(json "b.get('version', '')")
    pass terms "current version $TERMS_VERSION"
else
    fail terms "$(why)"
fi
EMAIL="smoke+$(date -u +%Y%m%d%H%M%S)$RANDOM@smoke.glow.test"   # a test account: glow/users.py is_test_email
PASSWORD=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
python3 - "$EMAIL" "$PASSWORD" "$TERMS_VERSION" >"$WORK/signup.json" <<'PY'
import json, sys
print(json.dumps({"email": sys.argv[1], "password": sys.argv[2], "terms_version": sys.argv[3]}))
PY
call POST /api/auth/signup -H 'Content-Type: application/json' --data-binary "@$WORK/signup.json"
SIGNED_IN=0
if [ "$CODE" = 201 ]; then
    SIGNED_IN=1
    pass signup "user $(json "b['user']['id']") (smoke+…@smoke.glow.test, a test account)"
else
    fail signup "$(why)"
fi

# 4. upload a small generated clip: picture and sound, no people
CLIP=$WORK/smoke.mp4
if command -v ffmpeg >/dev/null 2>&1 && ffmpeg -hide_banner -loglevel error -y \
        -f lavfi -i testsrc=size=320x240:rate=30:duration=4 -f lavfi -i sine=frequency=440:duration=4 \
        -c:v libx264 -pix_fmt yuv420p -c:a aac -b:a 64k -shortest -movflags +faststart "$CLIP"; then
    CLIP_FROM="made with ffmpeg"
else
    cp "$HERE/smoke_clip.mp4" "$CLIP"
    CLIP_FROM="scripts/smoke_clip.mp4"
fi
RUN_ID=""
if [ "$SIGNED_IN" = 1 ]; then
    call POST "/api/runs?name=smoke.mp4&festival=beachplease" -H 'Content-Type: video/mp4' --data-binary "@$CLIP"
    if [ "$CODE" = 201 ]; then
        RUN_ID=$(json "b['id']")
        pass upload "run $RUN_ID, event $(json "(b.get('event') or {}).get('id') or b.get('reference', '?')") ($CLIP_FROM)"
    else
        fail upload "$(why) ($CLIP_FROM)"
    fi
else
    skip upload "not signed in"
fi

# 5. follow the run's events until it is finished or failed (Server-Sent Events: the stream ends at the last one)
if [ -n "$RUN_ID" ]; then
    curl -sS -N -b "$JAR" --max-time "$RUN_TIMEOUT_S" -o "$WORK/events" -w '%{http_code}' \
        "$BASE/api/runs/$RUN_ID/events" >"$WORK/events_code" 2>"$WORK/curl_err"
    CURL_EXIT=$?
    CODE=$(cat "$WORK/events_code")
    [ -n "$CODE" ] || CODE=000
    python3 - "$WORK/events" >"$BODY" <<'PY'
import json, sys
events = [json.loads(line[6:]) for line in open(sys.argv[1]) if line.startswith("data: ") and line[6:].strip() != "{}"]
print(json.dumps({"events": events}))
PY
    STATE=$(json "b['events'][-1].get('state', '?') if b.get('events') else 'none'")
    STEPS=$(json "len(b.get('events', []))")
    if [ "$STATE" = finished ]; then
        pass run "finished after $STEPS events, ok: $(json "b['events'][-1].get('ok')")"
        json "'\n'.join(['problem: ' + str(p) for p in b['events'][-1].get('problems') or []] + ['failed check: ' + str(c) for c in b['events'][-1].get('failed_checks') or []])" \
            | while IFS= read -r line; do note "$line"; done
        [ "$(json "b['events'][-1].get('ok')")" = True ] \
            || note "(the clip is a test pattern with a 440 Hz tone: GLOW's own checks may fail on it; the chain ran)"
    elif [ "$STATE" = failed ]; then
        fail run "failed after $STEPS events: $(json "b['events'][-1].get('error')")"
    elif [ "$CURL_EXIT" = 28 ]; then
        fail run "no end within ${RUN_TIMEOUT_S} s (last state: $STATE, $STEPS events)"
    else
        fail run "the stream ended without an end (last state: $STATE, curl exit $CURL_EXIT) $(why)"
    fi
else
    skip run "no upload"
fi

# 6. the signed-in fan's own pages
if [ "$SIGNED_IN" = 1 ]; then
    call GET /api/me
    if [ "$CODE" = 200 ]; then pass me "role $(json "b.get('user', b).get('role')")"; else fail me "$(why)"; fi
    call GET /api/me/stats
    if [ "$CODE" = 200 ]; then
        pass me/stats "$(json "', '.join(f'{k} {v}' for k, v in b.items())")"
    else
        fail me/stats "$(why)"
    fi
    call GET /api/me/perks
    if [ "$CODE" = 200 ]; then
        pass me/perks "$(json "', '.join(f'{k}: {len(v)}' for k, v in b.items() if isinstance(v, list)) or str(b)[:200]")"
    else
        fail me/perks "$(why)"
    fi
    call POST /api/auth/logout
else
    skip me "not signed in"
fi

if [ "$FAILED" = 0 ]; then echo "ALL PASSED"; else echo "SOME STEPS FAILED"; fi
exit "$FAILED"
