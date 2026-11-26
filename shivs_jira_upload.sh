#!/usr/bin/env bash
# VERSION: 1.0.0
# Attach fetched logs to a Jira ticket -- run it as `glj`.
#
#   glj --setup                 store your Jira site, email and API token
#   glj PROD-1234               attach the most recent run folder
#   glj PROD-1234 <path>        attach a specific run folder or file
#
# Log folders are tarred and gzipped before upload. Journald text compresses
# about 35x, which is the difference between "too big for Jira" and "fine".
set -euo pipefail
shopt -s nullglob

LOG_ROOT="$HOME"
ARCHIVE_DIR="OLD_LOGS"

# Site and email are not secret and live here.
JIRA_CONF="$LOG_ROOT/.gl_jira"
# The API token is. Same model as ~/.netrc or ~/.aws/credentials: a file only
# you can read. Never passed on a command line, where `ps` would show it.
JIRA_TOKEN_FILE="$LOG_ROOT/.gl_jira_token"

API="rest/api/3"

die() { printf '  %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------

usage() {
  cat >&2 <<'USAGE'
Usage:
  glj --setup                  store your Jira site, email and API token
  glj <TICKET>                 attach the most recent log run
  glj <TICKET> <path>          attach a specific run folder or file
  glj <TICKET> <path> --yes    skip the confirmation prompt
  glj <TICKET> <path> --dry-run  pack and check, but don't upload

  TICKET: a key such as PROD-1234, or a link pasted from the browser, e.g.
          https://your-site.atlassian.net/browse/PROD-1234
USAGE
  exit 1
}

# --- credentials ------------------------------------------------------------

setup() {
  local site email token token2
  echo
  echo "  Jira setup. The token is stored in $JIRA_TOKEN_FILE, readable only by you."
  echo "  Create one at: https://id.atlassian.com/manage-profile/security/api-tokens"
  echo

  printf '  Jira site (e.g. vitalbio.atlassian.net): '
  read -r site
  site="${site#https://}"; site="${site#http://}"; site="${site%/}"
  [[ -n "$site" ]] || die "No site given, nothing saved."

  printf '  Your Jira email: '
  read -r email
  [[ -n "$email" ]] || die "No email given, nothing saved."

  # -s so the token is never echoed to the screen or into scrollback.
  printf '  API token (not shown as you type/paste): '
  read -rs token; echo
  [[ -n "$token" ]] || die "No token given, nothing saved."
  printf '  Again to confirm: '
  read -rs token2; echo
  [[ "$token" == "$token2" ]] || die "The two tokens didn't match, nothing saved."

  printf 'JIRA_SITE=%s\nJIRA_EMAIL=%s\n' "$site" "$email" > "$JIRA_CONF"
  ( umask 077; printf '%s' "$token" > "$JIRA_TOKEN_FILE" )
  chmod 600 "$JIRA_TOKEN_FILE"
  unset token token2

  echo
  echo "  Saved. Checking it works..."
  load_creds
  local limit
  limit="$(attachment_limit)" || die "Couldn't reach Jira with those details. Re-run glj --setup."
  printf '  Connected to %s. Attachment limit is %s.\n' "$JIRA_SITE" "$(human "$limit")"
  echo "  Try it:  glj PROD-1234"
  exit 0
}

load_creds() {
  [[ -f "$JIRA_CONF" ]] || die "No Jira details saved yet. Run: glj --setup"
  # shellcheck disable=SC1090
  . "$JIRA_CONF"
  : "${JIRA_SITE:?JIRA_SITE missing from $JIRA_CONF -- re-run glj --setup}"
  : "${JIRA_EMAIL:?JIRA_EMAIL missing from $JIRA_CONF -- re-run glj --setup}"

  if [[ -n "${JIRA_API_TOKEN:-}" ]]; then
    JIRA_TOKEN="$JIRA_API_TOKEN"
  elif [[ -f "$JIRA_TOKEN_FILE" ]]; then
    JIRA_TOKEN="$(cat "$JIRA_TOKEN_FILE")"
  else
    die "No API token saved. Run: glj --setup"
  fi
  [[ -n "$JIRA_TOKEN" ]] || die "The saved token is empty. Run: glj --setup"
}

# curl reads credentials from stdin via -K, so the token never appears in the
# process list the way `curl -u user:token` would.
jira_curl() {
  printf 'user = "%s:%s"\n' "$JIRA_EMAIL" "$JIRA_TOKEN" \
    | curl -sS -K - --max-time 300 "$@"
}

# --- jira queries -----------------------------------------------------------

# Doubles as the credential check: 401 here means bad email/token.
attachment_limit() {
  local body code
  body="$(jira_curl -w '\n%{http_code}' \
    -H 'Accept: application/json' \
    "https://$JIRA_SITE/$API/attachment/meta")" || return 1
  code="${body##*$'\n'}"; body="${body%$'\n'*}"
  [[ "$code" == "200" ]] || return 1
  [[ "$(printf '%s' "$body" | jq -r '.enabled')" == "true" ]] \
    || die "Attachments are disabled on $JIRA_SITE."
  printf '%s' "$body" | jq -r '.uploadLimit'
}

# Returns the ticket summary, so you can see what you're about to attach to.
issue_summary() {
  local key="$1" body code
  body="$(jira_curl -w '\n%{http_code}' \
    -H 'Accept: application/json' \
    "https://$JIRA_SITE/$API/issue/$key?fields=summary")" || return 1
  code="${body##*$'\n'}"; body="${body%$'\n'*}"
  case "$code" in
    200) printf '%s' "$body" | jq -r '.fields.summary' ;;
    404) die "$key doesn't exist, or your account can't see it." ;;
    401) die "Jira rejected your credentials. Re-run: glj --setup" ;;
    *)   die "Jira returned HTTP $code looking up $key." ;;
  esac
}

# --- helpers ----------------------------------------------------------------

human() {
  awk -v b="$1" 'BEGIN{
    if (b < 1024) { printf "%d B", b }
    else if (b < 1048576) { printf "%.1f KB", b/1024 }
    else if (b < 1073741824) { printf "%.1f MB", b/1048576 }
    else { printf "%.2f GB", b/1073741824 }
  }'
}

size_of() { stat -f %z "$1" 2>/dev/null || stat -c %s "$1" 2>/dev/null || echo 0; }

# Accepts a bare key (PROD-1234) or anything you can copy out of the browser:
#   https://site.atlassian.net/browse/PROD-1234
#   https://site.atlassian.net/browse/PROD-1234?atlOrigin=eyJp...
#   https://site.atlassian.net/jira/software/projects/X/boards/1?selectedIssue=PROD-1234
# Case doesn't matter and surrounding whitespace from a sloppy paste is fine.
normalize_ticket() {
  local t="$1"

  # Trim whitespace, including the newline a paste sometimes drags along.
  t="${t#"${t%%[![:space:]]*}"}"
  t="${t%"${t##*[![:space:]]}"}"

  # Board links carry the key in a query parameter; issue links put it in the
  # path. Check the parameter first -- board URLs have no /browse/ segment.
  case "$t" in
    *selectedIssue=*) t="${t##*selectedIssue=}" ;;
    */browse/*)       t="${t##*/browse/}" ;;
  esac

  # Drop whatever trails the key: ?query, #fragment, a stray slash.
  t="${t%%\?*}"; t="${t%%#*}"; t="${t%%&*}"; t="${t%%/*}"

  # bash 3.2 on macOS has no ${t^^}.
  printf '%s' "$t" | tr '[:lower:]' '[:upper:]'
}

# Newest timestamped run folder across today's logs and the archive.
newest_run() {
  local d
  for d in "$LOG_ROOT"/LOGS_*/*/*/ "$LOG_ROOT/$ARCHIVE_DIR"/LOGS_*/*/*/; do
    [[ -d "$d" ]] && printf '%s\n' "${d%/}"
  done | sort -r | head -1
}

# --- main -------------------------------------------------------------------

[[ $# -ge 1 ]] || usage
[[ "$1" == "--setup" ]] && { setup; }
[[ "$1" == "-h" || "$1" == "--help" ]] && usage

RAW_TICKET="$1"; shift
TICKET="$(normalize_ticket "$RAW_TICKET")"
[[ "$TICKET" =~ ^[A-Z][A-Z0-9]*-[0-9]+$ ]] \
  || die "$(printf "Couldn't find a ticket key in '%s'.\n  Paste a key like PROD-1234, or a link to the ticket." "$RAW_TICKET")"

TARGET=""
ASSUME_YES=0
DRY_RUN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes|-y)   ASSUME_YES=1; shift ;;
    --dry-run)  DRY_RUN=1; shift ;;
    -*)         die "Unknown option '$1'." ;;
    *)          [[ -n "$TARGET" ]] && die "Only one path at a time."
                TARGET="$1"; shift ;;
  esac
done

command -v jq >/dev/null 2>&1 || die "jq is required but not installed."

if [[ -z "$TARGET" ]]; then
  TARGET="$(newest_run)"
  [[ -n "$TARGET" ]] || die "No log runs found under $LOG_ROOT. Fetch some first with gl."
  printf '  Using the most recent run: %s\n' "${TARGET#$LOG_ROOT/}"
fi
[[ -e "$TARGET" ]] || die "No such file or folder: $TARGET"

load_creds

LIMIT="$(attachment_limit)" || die "Couldn't reach Jira. Check the network, or re-run glj --setup."
SUMMARY="$(issue_summary "$TICKET")"

# --- pack -------------------------------------------------------------------

WORK="$(mktemp -d "${TMPDIR:-/tmp}/glj.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

if [[ -d "$TARGET" ]]; then
  BASE="$(basename "$TARGET")"
  PARENT="$(basename "$(dirname "$TARGET")")"
  UPLOAD="$WORK/${PARENT}_${BASE}.tar.gz"
  RAW="$(find "$TARGET" -type f -exec ls -l {} \; | awk '{s+=$5} END{print s+0}')"
  printf '  Packing %s ... ' "$BASE"
  # COPYFILE_DISABLE stops macOS tar from adding ._ metadata files.
  COPYFILE_DISABLE=1 tar czf "$UPLOAD" -C "$(dirname "$TARGET")" "$BASE"
  PACKED="$(size_of "$UPLOAD")"
  if [[ "$RAW" -gt 0 && "$PACKED" -gt 0 ]]; then
    printf '%s -> %s (%sx smaller)\n' "$(human "$RAW")" "$(human "$PACKED")" \
      "$(awk -v a="$RAW" -v b="$PACKED" 'BEGIN{printf "%.0f", a/b}')"
  else
    printf '%s\n' "$(human "$PACKED")"
  fi
else
  UPLOAD="$TARGET"
  PACKED="$(size_of "$UPLOAD")"
fi

if [[ "$PACKED" -gt "$LIMIT" ]]; then
  die "$(printf 'Too big: %s, and %s allows %s.\n  Fetch a narrower time range and try again.' \
        "$(human "$PACKED")" "$JIRA_SITE" "$(human "$LIMIT")")"
fi

# --- confirm ----------------------------------------------------------------

echo
printf '  Ticket:  %s  %s\n' "$TICKET" "$SUMMARY"
printf '  File:    %s  (%s)\n' "$(basename "$UPLOAD")" "$(human "$PACKED")"
printf '  To:      https://%s/browse/%s\n' "$JIRA_SITE" "$TICKET"
echo

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "  --dry-run: stopping here, nothing uploaded."
  exit 0
fi

if [[ "$ASSUME_YES" -ne 1 ]]; then
  printf '  Attach it? [y/N] '
  read -r reply
  [[ "$reply" =~ ^[Yy]$ ]] || { echo "  Cancelled, nothing uploaded."; exit 0; }
fi

# --- upload -----------------------------------------------------------------

RESP="$(jira_curl -w '\n%{http_code}' \
  -X POST \
  -H 'X-Atlassian-Token: no-check' \
  -H 'Accept: application/json' \
  --form "file=@$UPLOAD" \
  "https://$JIRA_SITE/$API/issue/$TICKET/attachments")" \
  || die "Upload failed -- couldn't reach $JIRA_SITE."

CODE="${RESP##*$'\n'}"; BODY="${RESP%$'\n'*}"

case "$CODE" in
  200)
    printf '  Attached %s to %s\n' \
      "$(printf '%s' "$BODY" | jq -r '.[0].filename')" "$TICKET"
    printf '  https://%s/browse/%s\n' "$JIRA_SITE" "$TICKET"
    ;;
  403) die "Your account isn't allowed to attach files to $TICKET." ;;
  404) die "$TICKET disappeared, or your account can't see it." ;;
  413) die "$JIRA_SITE rejected the file as too large (limit $(human "$LIMIT"))." ;;
  *)   die "$(printf 'Upload failed with HTTP %s:\n  %s' "$CODE" "$BODY")" ;;
esac
