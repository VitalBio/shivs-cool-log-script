#!/usr/bin/env bash
# VERSION: 3.8.0      (one number across all three scripts and the app)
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

# The same history file the fetch script writes. Noting the ticket here is what
# lets The Lore Keeper show which ticket a run ended up on.
HISTORY_FILE="$LOG_ROOT/.gl_history.jsonl"

json_escape() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

record_ticket() {
  local src="$1" rel
  [[ -f "$src" ]] && src="$(dirname "$src")"
  rel="${src#"$LOG_ROOT"/}"
  rel="${rel#"$ARCHIVE_DIR"/}"
  # Only record real run folders, so attaching a file from elsewhere doesn't
  # invent a history entry that points nowhere.
  [[ -d "$LOG_ROOT/$rel" || -d "$LOG_ROOT/$ARCHIVE_DIR/$rel" ]] || return 0
  printf '{"v":1,"kind":"ticket","at":"%s","run_dir":"%s","ticket":"%s"}\n' \
    "$(date '+%Y-%m-%dT%H:%M:%S')" "$(json_escape "$rel")" "$(json_escape "$TICKET")" \
    >> "$HISTORY_FILE" 2>/dev/null || true
}

# ---------------------------------------------------------------------------

usage() {
  cat >&2 <<'USAGE'
Usage:
  glj --setup                  store your Jira site, email and API token
  glj <TICKET>                 attach the most recent log run
  glj <TICKET> <path>          attach a specific run folder or file
  glj <TICKET> <path> --yes    skip the confirmation prompt
  glj <TICKET> <path> --dry-run  check sizes, but don't upload
  glj <TICKET> <path> --separate force one attachment per log file
  glj <TICKET> <path> --archive  force a single .tar.gz

  TICKET: a key such as PROD-1234, or a link pasted from the browser, e.g.
          https://your-site.atlassian.net/browse/PROD-1234
USAGE
  exit 1
}

# --- credentials ------------------------------------------------------------

# Save credentials, but only ones that work.
#
# Checking before writing rather than after is the difference between a bad
# token leaving your working setup alone and a bad token replacing it. The
# check is a real request, so a typo in the site, the email or the token all
# come back as themselves rather than as "it didn't attach" an hour later.
store_credentials() {
  local site="$1" email="$2" token="$3"
  site="${site#https://}"; site="${site#http://}"; site="${site%/}"
  [[ -n "$site"  ]] || die "No Jira site given, nothing saved."
  [[ -n "$email" ]] || die "No Jira email given, nothing saved."
  [[ -n "$token" ]] || die "No API token given, nothing saved."

  local limit
  JIRA_SITE="$site" JIRA_EMAIL="$email" JIRA_TOKEN="$token"
  limit="$(attachment_limit)" || die "$(printf 'Jira would not accept those details, so nothing was saved.\n  Check the site, the email and that the token has not been revoked.')"

  printf 'JIRA_SITE=%s\nJIRA_EMAIL=%s\n' "$site" "$email" > "$JIRA_CONF"
  ( umask 077; printf '%s' "$token" > "$JIRA_TOKEN_FILE" )
  chmod 600 "$JIRA_TOKEN_FILE"
  printf '  Connected to %s. Attachment limit is %s.\n' "$site" "$(human "$limit")"
}

# Non-interactive setup, for a front end. Three lines on stdin: site, email,
# token. Nothing is echoed and nothing lands in an argument list, where every
# process on the machine could read it. The same files, the same modes and the
# same check as --setup, so a window and a terminal cannot set this up two
# different ways.
save_credentials() {
  local site email token
  IFS= read -r site  || true
  IFS= read -r email || true
  IFS= read -r token || true
  store_credentials "$site" "$email" "$token"
  exit 0
}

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

  echo
  echo "  Checking those details before saving anything..."
  store_credentials "$site" "$email" "$token"
  unset token token2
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

# A run folder keeps its name when the day rolls over and it is moved into the
# archive, so a path recorded yesterday -- LOGS_12_02_26/host/stamp -- no longer
# resolves from $HOME. Try it as given, then under the log root, then under the
# archive, which is where anything older than today has ended up.
resolve_target() {
  local t="$1" c
  if [[ -e "$t" ]]; then printf '%s' "$t"; return 0; fi
  case "$t" in /*) return 1 ;; esac
  for c in "$LOG_ROOT/$t" "$LOG_ROOT/$ARCHIVE_DIR/$t"; do
    if [[ -e "$c" ]]; then printf '%s' "$c"; return 0; fi
  done
  return 1
}

# Newest timestamped run folder across today's logs and the archive.
newest_run() {
  local d
  for d in "$LOG_ROOT"/LOGS_*/*/*/ "$LOG_ROOT/$ARCHIVE_DIR"/LOGS_*/*/*/; do
    [[ -d "$d" ]] && printf '%s\n' "${d%/}"
  done | sort -r | head -1
}

# A directory target is tarred whole -- every file under it, not just the .txt
# files counted a moment ago. Pointed at $HOME that means ~/.gl_jira_token and
# ~/.ssh inside an attachment anyone on the ticket can download. One mistyped
# argument should not publish a credential, so the targets that would are
# refused before anything is read, packed or sent.
#
# The check is on paths rather than on contents: cheap, and it cannot be fooled
# by a tree too big to walk. Both sides are resolved with `pwd -P` so a symlink
# or /System/Volumes/Data in front of $HOME does not slip past the comparison.
abs_dir() { ( cd "$1" 2>/dev/null && pwd -P ); }

refuse_sweeping_target() {
  local t="$1" dir secret sdir root
  [[ -d "$t" ]] || return 0           # a single file is only ever itself
  dir="$(abs_dir "$t")" || return 0
  [[ -n "$dir" ]] || return 0

  for root in "$HOME" /; do
    root="$(abs_dir "$root")" || root=""
    [[ -n "$root" && "$dir" == "$root" ]] && die "$(printf \
      'Refusing to attach all of %s.\n  Everything under it would be packed into the ticket, credentials included.\n  Point glj at a run folder instead, e.g. the one gl just wrote.' "$t")"
  done

  for secret in "$JIRA_TOKEN_FILE" "$JIRA_CONF" "$HOME/.ssh"; do
    [[ -e "$secret" ]] || continue
    sdir="$(abs_dir "$(dirname "$secret")")" || sdir=""
    [[ -n "$sdir" ]] || continue
    secret="$sdir/$(basename "$secret")"
    case "$secret" in
      "$dir"/*) die "$(printf \
        'Refusing to attach %s: it holds %s.\n  Packing it would put that file on the ticket for anyone to download.\n  Point glj at a run folder instead.' "$t" "$secret")" ;;
    esac
  done
  return 0
}

# --- main -------------------------------------------------------------------

[[ $# -ge 1 ]] || usage
[[ "$1" == "--setup" ]] && { setup; }
# Undocumented in --help on purpose: this is how The Lore Keeper's setup dialog
# saves credentials, not something to type. Typing it would mean pasting a
# token into a terminal, which --setup already does better.
[[ "$1" == "--save-credentials" ]] && { save_credentials; }
[[ "$1" == "-h" || "$1" == "--help" ]] && usage

RAW_TICKET="$1"; shift
TICKET="$(normalize_ticket "$RAW_TICKET")"
[[ "$TICKET" =~ ^[A-Z][A-Z0-9]*-[0-9]+$ ]] \
  || die "$(printf "Couldn't find a ticket key in '%s'.\n  Paste a key like PROD-1234, or a link to the ticket." "$RAW_TICKET")"

TARGET=""
ASSUME_YES=0
DRY_RUN=0
FORCE_MODE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes|-y)    ASSUME_YES=1; shift ;;
    --dry-run)   DRY_RUN=1; shift ;;
    --separate)  FORCE_MODE="separate"; shift ;;
    --archive)   FORCE_MODE="archive"; shift ;;
    -*)          die "Unknown option '$1'." ;;
    *)           [[ -n "$TARGET" ]] && die "Only one path at a time."
                 TARGET="$1"; shift ;;
  esac
done

command -v jq >/dev/null 2>&1 || die "jq is required but not installed."

if [[ -z "$TARGET" ]]; then
  TARGET="$(newest_run)"
  [[ -n "$TARGET" ]] || die "No log runs found under $LOG_ROOT. Fetch some first with gl."
  printf '  Using the most recent run: %s\n' "${TARGET#$LOG_ROOT/}"
fi
ASKED="$TARGET"
TARGET="$(resolve_target "$ASKED")" || die "$(printf "No such file or folder: %s\n  Looked in %s and %s." \
  "$ASKED" "$LOG_ROOT" "$LOG_ROOT/$ARCHIVE_DIR")"
refuse_sweeping_target "$TARGET"

load_creds

LIMIT="$(attachment_limit)" || die "Couldn't reach Jira. Check the network, or re-run glj --setup."
SUMMARY="$(issue_summary "$TICKET")"

# --- decide what to send ----------------------------------------------------
#
# Separate .txt files are nicer on the ticket: Jira previews them in the
# browser, so people read them without downloading and unpacking anything.
# That only works while every file is under the instance's limit, so an
# oversized run falls back to a single tar.gz (journald text packs ~30x).

WORK="$(mktemp -d "${TMPDIR:-/tmp}/glj.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

UPLOADS=()
MODE=""
TOTAL=0

if [[ -f "$TARGET" ]]; then
  MODE="single"
  UPLOADS=("$TARGET")
  TOTAL="$(size_of "$TARGET")"
else
  FILES=()
  while IFS= read -r f; do FILES+=("$f"); done < <(find "$TARGET" -type f -name '*.txt' | sort)
  [[ ${#FILES[@]} -gt 0 ]] || die "No .txt log files found in $TARGET"

  RAW=0
  BIGGEST=0
  for f in "${FILES[@]}"; do
    sz="$(size_of "$f")"
    RAW=$((RAW + sz))
    [[ "$sz" -gt "$BIGGEST" ]] && BIGGEST="$sz"
  done

  if [[ -n "$FORCE_MODE" ]]; then
    MODE="$FORCE_MODE"
  elif [[ "$BIGGEST" -le "$LIMIT" ]]; then
    MODE="separate"
  else
    MODE="archive"
  fi

  if [[ "$MODE" == "separate" ]]; then
    UPLOADS=("${FILES[@]}")
    TOTAL="$RAW"
    if [[ "$BIGGEST" -gt "$LIMIT" ]]; then
      die "$(printf 'The largest file is %s and %s allows %s.\n  Drop --separate to send a compressed archive instead, or fetch a narrower range.' \
            "$(human "$BIGGEST")" "$JIRA_SITE" "$(human "$LIMIT")")"
    fi
  else
    BASE="$(basename "$TARGET")"
    PARENT="$(basename "$(dirname "$TARGET")")"
    ARCHIVE="$WORK/${PARENT}_${BASE}.tar.gz"
    [[ -z "$FORCE_MODE" ]] && \
      printf '  Largest file is %s, over the %s limit -- packing instead.\n' \
        "$(human "$BIGGEST")" "$(human "$LIMIT")"
    printf '  Packing %s ... ' "$BASE"
    # COPYFILE_DISABLE stops macOS tar from adding ._ metadata files.
    COPYFILE_DISABLE=1 tar czf "$ARCHIVE" -C "$(dirname "$TARGET")" "$BASE"
    UPLOADS=("$ARCHIVE")
    TOTAL="$(size_of "$ARCHIVE")"
    printf '%s -> %s (%sx smaller)\n' "$(human "$RAW")" "$(human "$TOTAL")" \
      "$(awk -v a="$RAW" -v b="$TOTAL" 'BEGIN{printf "%.0f", (b>0)? a/b : 0}')"
  fi
fi

# A single file given by hand still has to fit.
if [[ "$MODE" == "single" && "$TOTAL" -gt "$LIMIT" ]]; then
  die "$(printf 'Too big: %s, and %s allows %s.' \
        "$(human "$TOTAL")" "$JIRA_SITE" "$(human "$LIMIT")")"
fi

# --- confirm ----------------------------------------------------------------

echo
printf '  Ticket:  %s  %s\n' "$TICKET" "$SUMMARY"
if [[ ${#UPLOADS[@]} -eq 1 ]]; then
  printf '  File:    %s  (%s)\n' "$(basename "${UPLOADS[0]}")" "$(human "$TOTAL")"
else
  printf '  Files:   %s attachments, %s total\n' "${#UPLOADS[@]}" "$(human "$TOTAL")"
  for f in "${UPLOADS[@]}"; do
    printf '             %-52s %s\n' "$(basename "$f")" "$(human "$(size_of "$f")")"
  done
fi
printf '  To:      https://%s/browse/%s\n' "$JIRA_SITE" "$TICKET"
echo

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "  --dry-run: stopping here, nothing uploaded."
  exit 0
fi

if [[ "$ASSUME_YES" -ne 1 ]]; then
  printf '  Attach %s? [y/N] ' "$([[ ${#UPLOADS[@]} -eq 1 ]] && echo "it" || echo "them")"
  read -r reply || reply=""
  [[ "$reply" =~ ^[Yy]$ ]] || { echo "  Cancelled, nothing uploaded."; exit 0; }
fi

# --- upload -----------------------------------------------------------------
#
# One request per file. The API accepts several at once, but it is not stated
# whether uploadLimit is measured per file or per request -- one file per
# request is correct under either reading.
#
# A front end that wants to draw a progress bar sets GL_PROGRESS=1 and reads
# these, exactly as it does for a fetch. The names come first because an
# attach, unlike a fetch, does not know how many circles it needs until the
# size arithmetic above has decided between one archive and N files.
#
#   GL_STEP     <index> <total> <filename>   once per attachment, before any go
#   GL_PROGRESS <finished> <total> <filename about to go, or - when done>
#   GL_RESULT   <index> <ok|failed>          how the attachment at <index> ended
#
progress() {
  [[ -n "${GL_PROGRESS:-}" ]] || return 0
  printf 'GL_PROGRESS %s %s %s\n' "$1" "${#UPLOADS[@]}" "$2"
}

result() {
  [[ -n "${GL_PROGRESS:-}" ]] || return 0
  printf 'GL_RESULT %s %s\n' "$1" "$2"
}

if [[ -n "${GL_PROGRESS:-}" ]]; then
  INDEX=0
  for f in "${UPLOADS[@]}"; do
    printf 'GL_STEP %s %s %s\n' "$INDEX" "${#UPLOADS[@]}" "$(basename "$f")"
    INDEX=$((INDEX + 1))
  done
fi

DONE=0
FAILED=()
INDEX=0

for f in "${UPLOADS[@]}"; do
  name="$(basename "$f")"
  progress "$INDEX" "$name"
  if ! RESP="$(jira_curl -w '\n%{http_code}' \
        -X POST \
        -H 'X-Atlassian-Token: no-check' \
        -H 'Accept: application/json' \
        --form "file=@$f" \
        "https://$JIRA_SITE/$API/issue/$TICKET/attachments")"; then
    FAILED+=("$name (couldn't reach $JIRA_SITE)")
    result "$INDEX" failed
    INDEX=$((INDEX + 1))
    continue
  fi
  CODE="${RESP##*$'\n'}"; BODY="${RESP%$'\n'*}"
  case "$CODE" in
    200) DONE=$((DONE + 1))
         printf '  attached %s\n' "$(printf '%s' "$BODY" | jq -r '.[0].filename')" ;;
    403) FAILED+=("$name (not allowed to attach to $TICKET)") ;;
    404) FAILED+=("$name ($TICKET not visible to your account)") ;;
    413) FAILED+=("$name (rejected as too large)") ;;
    *)   FAILED+=("$name (HTTP $CODE)") ;;
  esac
  result "$INDEX" "$([[ "$CODE" == "200" ]] && echo ok || echo failed)"
  INDEX=$((INDEX + 1))
done
progress "${#UPLOADS[@]}" "-"

echo
if [[ ${#FAILED[@]} -eq 0 ]]; then
  printf '  Done -- %s attached to %s\n' \
    "$([[ "$DONE" -eq 1 ]] && echo "1 file" || echo "$DONE files")" "$TICKET"
  printf '  https://%s/browse/%s\n' "$JIRA_SITE" "$TICKET"
  record_ticket "$TARGET"
else
  # Say plainly what did land -- those attachments are on the ticket already.
  printf '  %s of %s attached. These did not:\n' "$DONE" "${#UPLOADS[@]}" >&2
  for m in "${FAILED[@]}"; do printf '    %s\n' "$m" >&2; done
  printf '  https://%s/browse/%s\n' "$JIRA_SITE" "$TICKET" >&2
  exit 1
fi
