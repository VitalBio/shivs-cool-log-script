#!/usr/bin/env bash
# VERSION: 3.8.0      (one number across all three scripts and the app)
set -euo pipefail
shopt -s nullglob

ARCHIVE_DIR="OLD_LOGS"

# ---------------------------------------------------------------------------
# EDIT THIS: your account name on the lab devices -- the "shivthakar" part of
# shivthakar@cherry. Leave it empty to use your local Mac username, which only
# works when the two happen to match.
SSH_USER=""
# ---------------------------------------------------------------------------
# Override without editing the file, handy for testing another account:
#   LOG_SSH_USER=someone gl cherry
SSH_USER="${LOG_SSH_USER:-$SSH_USER}"

# ---------------------------------------------------------------------------
# EDIT THIS: devices that answer to a longer name on the network than the one
# you type. A QA instrument is reached by its short name plus its mainboard
# number, and that name works from the office and over the VPN alike, so it is
# simply the name used.
#
# The short name stays what you type, what the picker offers and what the
# history records; the long one is substituted at the moment of the ssh. That
# matters for more than tidiness: a run is recorded under a name that does not
# depend on where it was fetched from, so it re-downloads correctly from
# anywhere. Add a device here and commit it, like the service lists above.
ssh_name_for() {
  case "${1#rpi-}" in
  proto-0028)  echo "proto-0028-3725-007" ;;
  cherry)      echo "cherry-3725-015" ;;
  *)           echo "" ;;
  esac
}
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Work from home.
#
# The short names above follow a device around: they answer from the office,
# from home, from anywhere the device is reachable. The long ones are lab
# network names, and they answer on the lab network -- when their DNS record
# still points at the address the device is actually using, which is not a
# given.
#
# Normally this script works that out for itself; see host_answers. Turn this
# on to stop it trying. The name you type is then the name that gets used: no
# probing, no substitution. That is the right answer away from the lab, and it
# is also the quick one.
#
# On when ~/.gl_home exists. GL_HOME=1 or GL_HOME=0 overrides it for a single
# command, which is the quick way to test the other side without toggling.
HOME_FLAG="$HOME/.gl_home"
HOME_MODE=0
[[ -f "$HOME_FLAG" ]] && HOME_MODE=1
HOME_MODE="${GL_HOME:-$HOME_MODE}"
# ---------------------------------------------------------------------------

# Host keys. accept-new adds a device we have not connected to before, but
# still refuses if a known device's key has *changed* -- which is the case
# worth stopping for. Without it the first connection from the window fails
# with "Host key verification failed": ssh wants to ask whether to trust the
# key, and a window has no terminal to ask in. It bit as soon as devices
# started being reached by their full names, which nobody had in known_hosts.
SSH_OPTS=(-o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)

# How long to give a device to answer on port 22 before deciding it is not
# there. One that is answers in about 50ms, so this only costs anything in the
# case where using the name would have failed anyway -- and then it costs this
# instead of ssh's own much longer wait.
REACH_TIMEOUT=2

# Does this name resolve on whatever network we are on right now? Cheap, about
# 25ms, and a name that does not resolve cannot be worth probing.
host_resolves() {
  local name="$1"
  if command -v dscacheutil >/dev/null 2>&1; then          # macOS
    dscacheutil -q host -a name "$name" 2>/dev/null | grep -q '^ip_address:'
  elif command -v getent >/dev/null 2>&1; then             # Linux
    getent ahosts "$name" >/dev/null 2>&1
  elif command -v perl >/dev/null 2>&1; then               # Git Bash, and a fallback
    perl -MSocket -e 'exit(gethostbyname($ARGV[0]) ? 0 : 1)' "$name" 2>/dev/null
  else
    return 1        # can't tell, so don't gamble on the longer name
  fi
}

# Is there something at this name that answers ssh?
#
# This is what picks between the two names without anyone flipping a switch,
# and it asks the question that matters. Resolving is not the same as being
# there: a lab DNS record outlives the lease it was made for, so a long name
# can resolve beautifully and point at an address the device gave up days ago.
# That is not hypothetical -- it is what sent every fetch for proto-0028 to a
# dead 10.x address while the device sat answering on its short name.
host_answers() {
  local name="$1"
  host_resolves "$name" || return 1
  command -v nc >/dev/null 2>&1 || return 1   # can't tell, so don't gamble

  # macOS's nc needs -G for the *connect* timeout. -w there bounds idle reads
  # only, so a black-holed address hangs for 75 seconds; with -G it is 2. The
  # OpenBSD netcat on Linux has no -G and bounds the connect with -w.
  #
  # The help text is captured rather than piped into grep on purpose: `nc -h`
  # exits 1, and under `set -o pipefail` that fails the whole pipeline however
  # well the grep matched. Asking that way quietly answers "no -G" on every
  # Mac, which is the 75-second hang this function exists to avoid.
  local help opts=()
  help="$(nc -h 2>&1 || true)"
  case "$help" in
    *-G*) opts=(-G "$REACH_TIMEOUT" -w "$REACH_TIMEOUT") ;;
    *)    opts=(-w "$REACH_TIMEOUT") ;;
  esac
  nc -z ${opts[@]+"${opts[@]}"} "$name" 22 >/dev/null 2>&1
}

# Prints "user@host" when SSH_USER is set, bare "host" otherwise, using a
# device's full network name when something actually answers there and the
# short one otherwise. Work-from-home mode skips the question entirely.
ssh_target() {
  local host="$1" full
  if [[ "$HOME_MODE" != "1" ]]; then
    full="$(ssh_name_for "$host")"
    if [[ -n "$full" ]] && host_answers "$full"; then
      host="$full"
    fi
  fi
  if [[ -n "$SSH_USER" ]]; then
    printf '%s@%s' "$SSH_USER" "$host"
  else
    printf '%s' "$host"
  fi
}

# Add/edit service lists here. Keys are the device_type argument.
# (Plain case statement instead of an associative array so this also
# works on macOS's default bash 3.2, which has no `declare -A`.)
services_for() {
  case "$1" in
  cc)         echo "cc-driver-integrated.service conductor-integrated.service" ;;
  ht)         echo "ht-driver-integrated.service conductor-integrated.service" ;;
  ia)         echo "ia-driver-integrated.service conductor-integrated.service" ;;
  nuc)        echo "cc-driver-qa-cc-1c.service conductor-qa-cc-1c.service" ;;
  inst)       echo "cc-driver-integrated.service ht-driver-integrated.service ia-driver-integrated.service ch-driver-integrated.service conductor-integrated.service" ;;
  vkg)        echo "cc-driver-integrated.service ch-driver-integrated.service conductor-integrated.service" ;;
  *)          echo "" ;;
  esac
}

device_types() {
  echo "cc ht ia nuc inst vkg"
}


# ---------------------------------------------------------------------------
# EDIT THIS: the service list each device normally uses. This is used by the
# glm menu only -- it pre-selects the type so you can just press Enter. The
# command line always requires the type spelled out.
default_type_for() {
  case "${1#rpi-}" in
  cherry|proto-0028)  echo "inst" ;;
  loki)               echo "vkg" ;;
  *)                  echo "" ;;
  esac
}
# ---------------------------------------------------------------------------

usage() {
  echo "Usage:" >&2
  echo "  $0 <host>                                    follow conductor logs live (Ctrl-C stops)" >&2
  echo "  $0 [-n <nick>] <host> <type> [minutes]       fetch last N minutes (default 10)" >&2
  echo "  $0 [-n <nick>] <host> <type> <since> <until> fetch a specific time range" >&2
  echo "  $0 archive                                   archive today's LOGS_* folder now" >&2
  echo "  $0 home [on|off]                             reach devices by the name you type" >&2
  echo "" >&2
  echo "  host:         SSH host, e.g. rpi-tbn28. On its own, streams" >&2
  echo "                conductor-integrated.service live; nothing is saved." >&2
  echo "  type:         one of: $(device_types)  (required)" >&2
  echo "  minutes:      how many minutes of logs to pull, e.g. 10 (default: 10)" >&2
  echo "  since/until:  journalctl time strings, e.g. '12:00:00' or '2026-07-14 12:00:00'" >&2
  echo "  -n nickname:  label appended to every log filename, after the timestamp." >&2
  echo "                May appear anywhere on the line. Characters outside" >&2
  echo "                [A-Za-z0-9._-] are replaced with '_'." >&2
  exit 1
}

# Merge dir "$1" into "$ARCHIVE_DIR/$1". Safe to call even if that archive
# folder already exists (e.g. archived manually earlier today, then swept up
# again by the automatic archive on the next run) -- it merges instead of
# erroring or clobbering.
archive_dir() {
  local d="$1"
  mkdir -p "$ARCHIVE_DIR/$d"
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --remove-source-files "$d"/ "$ARCHIVE_DIR/$d"/
  else
    # Git Bash has no rsync. Recreate the tree and move the files across one
    # at a time -- slower, but these are small text files and it needs nothing
    # beyond find/mv.
    find "$d" -type d | while read -r sub; do
      mkdir -p "$ARCHIVE_DIR/$sub"
    done
    find "$d" -type f | while read -r f; do
      mv -f "$f" "$ARCHIVE_DIR/$f"
    done
  fi
  find "$d" -depth -type d -empty -delete
}

# Every fetch appends one line here, so The Lore Keeper shows runs made from
# a terminal too -- and so "the last 10 minutes" is remembered as the two
# timestamps it actually meant, which is what makes re-downloading it later work.
HISTORY_FILE="$HOME/.gl_history.jsonl"

# Minimal JSON string escaping. Most of these values are hostnames and
# timestamps, but a nickname or a hand-typed time could still hold a quote.
json_escape() {
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

# "N minutes ago" as an absolute local timestamp. BSD date (macOS) and GNU date
# (Linux, Git Bash) spell this differently, so try both and fall back to now.
minutes_ago() {
  date -v-"$1"M '+%Y-%m-%d %H:%M:%S' 2>/dev/null \
    || date -d "$1 minutes ago" '+%Y-%m-%d %H:%M:%S' 2>/dev/null \
    || date '+%Y-%m-%d %H:%M:%S'
}

record_run() {
  local minutes="null"
  [[ "$MODE" == "minutes" ]] && minutes="$WINDOW"
  printf '{"v":1,"kind":"run","at":"%s","host":"%s","host_short":"%s","type":"%s","mode":"%s","minutes":%s,"since":"%s","until":"%s","nick":"%s","run_dir":"%s","source":"%s"}\n' \
    "$(date '+%Y-%m-%dT%H:%M:%S')" \
    "$(json_escape "$HOST")" "$(json_escape "$HOST_SHORT")" \
    "$(json_escape "$DEVICE_TYPE")" "$MODE" "$minutes" \
    "$(json_escape "$HIST_SINCE")" "$(json_escape "$HIST_UNTIL")" \
    "$(json_escape "$NICKNAME")" "$(json_escape "$RUN_DIR")" \
    "${GL_SOURCE:-cli}" >> "$HISTORY_FILE" 2>/dev/null || true
}

# Small query interface so the menu front-end never has to parse this file.
case "${1:-}" in
  --list-types)    device_types; exit 0 ;;
  --list-services) services_for "${2:-}"; exit 0 ;;
  --default-type)  default_type_for "${2:-}"; exit 0 ;;
  --ssh-target)    ssh_target "${2:-}"; echo; exit 0 ;;
  --ssh-name)      ssh_name_for "${2:-}"; exit 0 ;;
  --home)          [[ "$HOME_MODE" == "1" ]] && echo on || echo off; exit 0 ;;
esac

# Pull the -n/--name flag out first so it can sit anywhere on the line, then
# hand the remaining words back to the positional parsing below untouched.
NICKNAME=""
ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--name)
      [[ $# -lt 2 ]] && { echo "$1 requires a nickname" >&2; usage; }
      NICKNAME="$2"
      shift 2
      ;;
    *)
      ARGS+=("$1")
      shift
      ;;
  esac
done
# ${ARGS[@]+...} guards against set -u tripping on an empty array under bash 3.2.
set -- ${ARGS[@]+"${ARGS[@]}"}

# Keep the nickname safe to paste into a filename.
SUFFIX=""
if [[ -n "$NICKNAME" ]]; then
  SUFFIX="_${NICKNAME//[^A-Za-z0-9._-]/_}"
fi

[[ $# -lt 1 ]] && usage

# A flag file rather than a setting inside this script, so an upgrade that
# replaces the script does not quietly switch it back off.
if [[ "$1" == "home" ]]; then
  case "${2:-}" in
    on)  : > "$HOME_FLAG"
         echo "Work from home on -- every device is reached by the name you type." ;;
    off) rm -f "$HOME_FLAG"
         echo "Work from home off -- the longer lab name is used when something answers there." ;;
    "")
      if [[ "$HOME_MODE" == "1" ]]; then
        echo "Work from home is ON. Every device is reached by the name you type."
        echo "Turn it off with: $0 home off"
      else
        echo "Work from home is OFF. Devices with a longer lab name, and what is there now:"
        # Keep this list in step with ssh_name_for above.
        for h in proto-0028 cherry; do
          full="$(ssh_name_for "$h")"
          [[ -z "$full" ]] && continue
          if host_answers "$full"; then
            printf '  %-14s -> %s\n' "$h" "$full"
          else
            printf '  %-14s -> %s is not answering, so %s is used\n' "$h" "$full" "$h"
          fi
        done
        echo "Turn it on with: $0 home on"
      fi
      ;;
    *) echo "Usage: $0 home [on|off]" >&2; exit 1 ;;
  esac
  exit 0
fi

if [[ "$1" == "archive" ]]; then
  [[ $# -ne 1 ]] && usage
  TODAY_DIR="LOGS_$(date +%m_%d_%y)"
  if [[ -d "$TODAY_DIR" ]]; then
    echo "Archiving $TODAY_DIR -> $ARCHIVE_DIR/$TODAY_DIR"
    archive_dir "$TODAY_DIR"
  else
    echo "No $TODAY_DIR folder found, nothing to archive."
  fi
  exit 0
fi

# A bare host and nothing else: stream the conductor journal to the terminal
# instead of saving anything. -t forces a remote TTY so Ctrl-C tears journalctl
# down on the far end, and exec hands off signal handling so Ctrl-C is a clean
# exit rather than a set -e abort.
if [[ $# -eq 1 ]]; then
  echo "Following conductor-integrated.service on $(ssh_target "$1") -- Ctrl-C to stop." >&2
  exec ssh "${SSH_OPTS[@]}" -t "$(ssh_target "$1")" "journalctl -u conductor-integrated.service -f"
fi

[[ $# -lt 2 || $# -gt 4 ]] && usage

HOST="$1"
DEVICE_TYPE="$2"

MODE="minutes"
WINDOW="10"
SINCE=""
UNTIL=""

if [[ $# -eq 4 ]]; then
  MODE="range"
  SINCE="$3"
  UNTIL="$4"
elif [[ $# -eq 3 ]]; then
  WINDOW="$3"
  if ! [[ "$WINDOW" =~ ^[0-9]+$ ]]; then
    echo "minutes must be a plain integer, got '$WINDOW'" >&2
    exit 1
  fi
fi

SERVICES="$(services_for "$DEVICE_TYPE")"
if [[ -z "$SERVICES" ]]; then
  echo "Unknown device type '$DEVICE_TYPE'. Valid: $(device_types)" >&2
  exit 1
fi

HOST_SHORT="${HOST#rpi-}"
OUT_DIR="LOGS_$(date +%m_%d_%y)"
TIMESTAMP="$(date +%m-%d-%yT%H-%M-%S)"

# Archive any LOGS_* folder left over from a previous day, automatically.
for d in LOGS_*/; do
  d="${d%/}"
  [[ "$d" == "$OUT_DIR" ]] && continue
  echo "Archiving old logs: $d -> $ARCHIVE_DIR/$d"
  archive_dir "$d"
done

# Each run gets its own timestamped subfolder under the device's folder.
RUN_DIR="$OUT_DIR/$HOST_SHORT/$TIMESTAMP$SUFFIX"
mkdir -p "$RUN_DIR"

if [[ "$MODE" == "range" ]]; then
  TIME_ARGS="-S $(printf '%q' "$SINCE") -U $(printf '%q' "$UNTIL")"
  HIST_SINCE="$SINCE"
  HIST_UNTIL="$UNTIL"
else
  # Stays relative on the wire: journalctl works "-10min" out on the device, so a
  # clock that disagrees with this Mac can't shift the window. The absolute
  # version is only written to the history, where it is what makes a later
  # re-download mean the same ten minutes.
  TIME_ARGS="-S $(printf '%q' "-${WINDOW}min")"
  HIST_SINCE="$(minutes_ago "$WINDOW")"
  HIST_UNTIL="$(date '+%Y-%m-%d %H:%M:%S')"
fi

FAILED=0
TOTAL=0
EMPTY=0
EMPTY_LIST=""

# journald prints "-- No entries --" when the window held nothing. That is a
# sixteen-byte file, so a check on size calls it a healthy log and a fetch
# where every service was quiet reads as a success. A real log line starts
# with a timestamp; journald's own notes are wrapped in dashes.
file_has_entries() {
  [[ -s "$1" ]] || return 1
  grep -qvE '^(--.*--[[:space:]]*|[[:space:]]*)$' "$1"
}
# Worked out once: ssh_target asks the resolver, and the answer will not change
# in the middle of one fetch.
TARGET="$(ssh_target "$HOST")"

# A front end that wants to draw a progress bar sets GL_PROGRESS=1 and reads
# these lines. They are deliberately machine-readable and separate from the
# human output above: a window parsing "Fetching ..." would break the first time
# anyone reworded it.
#
#   GL_PROGRESS <finished> <total> <service about to run, or - when done>
#   GL_RESULT   <index> <ok|failed>        how the service at <index> ended
#
SERVICE_COUNT=0
for service in $SERVICES; do SERVICE_COUNT=$((SERVICE_COUNT + 1)); done

progress() {
  [[ -n "${GL_PROGRESS:-}" ]] || return 0
  printf 'GL_PROGRESS %s %s %s\n' "$1" "$SERVICE_COUNT" "$2"
}

result() {
  [[ -n "${GL_PROGRESS:-}" ]] || return 0
  printf 'GL_RESULT %s %s\n' "$1" "$2"
}

INDEX=0
for service in $SERVICES; do
  TOTAL=$((TOTAL + 1))
  progress "$INDEX" "$service"
  short="${service%.service}"
  short="${short%-integrated}"
  outfile="$RUN_DIR/${HOST_SHORT}_${short//-/_}_log_${TIMESTAMP}${SUFFIX}.txt"

  # Build one quoted remote command string -- ssh just space-joins separate
  # argv entries without re-quoting them, which would split a "since" value
  # like "2026-07-14 12:00:00" into two words on the remote end.
  remote_cmd="journalctl -u $(printf '%q' "$service") -o short-iso-precise $TIME_ARGS"

  echo "Fetching $service from $TARGET -> $outfile"
  if ssh "${SSH_OPTS[@]}" "$TARGET" "$remote_cmd" > "$outfile"; then
    result "$INDEX" ok
    if ! file_has_entries "$outfile"; then
      EMPTY=$((EMPTY + 1))
      EMPTY_LIST="$EMPTY_LIST $short"
    fi
  else
    echo "  WARNING: failed to fetch $service from $HOST" >&2
    FAILED=$((FAILED + 1))
    result "$INDEX" failed
  fi
  INDEX=$((INDEX + 1))
done
progress "$SERVICE_COUNT" "-"

# Nothing came back at all. That is a failed fetch, not a quiet device, and
# saying so beats leaving a folder of empty files that looks like a result.
if [[ "$FAILED" -eq "$TOTAL" ]]; then
  rm -f "${RUN_DIR:?}"/*.txt
  rmdir "${RUN_DIR:?}" 2>/dev/null || true
  rmdir "$(dirname "${RUN_DIR:?}")" 2>/dev/null || true
  echo "" >&2
  echo "Could not reach $TARGET -- all $TOTAL services failed." >&2
  echo "Nothing was saved. The warnings above say why; the usual causes are" >&2
  echo "an SSH key that isn't on the device yet, or the device being off." >&2
  exit 1
fi

if [[ "$FAILED" -gt 0 ]]; then
  echo "" >&2
  echo "WARNING: $FAILED of $TOTAL services failed. The rest were saved." >&2
fi

# Reached the device, and it had nothing to say. Worth as much noise as a
# failure, because the folder looks identical to a good one from the outside.
SAVED=$((TOTAL - FAILED))
if [[ "$EMPTY" -gt 0 && "$EMPTY" -eq "$SAVED" ]]; then
  echo "" >&2
  echo "WARNING: every service came back with no entries." >&2
  echo "The device was reached and answered -- journald simply had nothing" >&2
  echo "logged in this window. Try a longer one, or check the clock on the" >&2
  echo "device if you expected something here." >&2
elif [[ "$EMPTY" -gt 0 ]]; then
  echo "" >&2
  echo "WARNING: no entries in this window from:$EMPTY_LIST" >&2
  echo "Those services may not be running." >&2
fi

# The menu passes GL_RUN_DIR_FILE so it can find out where the logs landed
# without having to parse the output below.
[[ -n "${GL_RUN_DIR_FILE:-}" ]] && printf '%s\n' "$RUN_DIR" > "$GL_RUN_DIR_FILE"

record_run

if [[ "$EMPTY" -gt 0 && "$EMPTY" -eq "$SAVED" ]]; then
  echo "Saved to $RUN_DIR/ -- but every file in it is empty."
else
  echo "Done. Logs saved to $RUN_DIR/"
fi
