#!/bin/bash
#
# update_pools_tmpdir.sh
#
# Give existing PHP-FPM pools their own temporary directory
# /var/lib/php/tmp/<POOL> (created via systemd-tmpfiles), set upload_tmp_dir and
# sys_temp_dir in the pool file and extend an existing open_basedir.
# Counterpart to create_vhost_pool.sh for pools that already exist.
#
# Without --apply nothing is written (preview only).
#
# Base paths can be overridden via environment variables (intended for tests only):
#   UPT_PHP_ETC        (default: /etc/php)
#   UPT_TMPFILES_DIR   (default: /etc/tmpfiles.d)
#   UPT_POOL_TMP_BASE  (default: /var/lib/php/tmp)
#   UPT_BACKUP_BASE    (default: /var/backups)
#   UPT_RELOAD_WAIT    (default: 10, seconds to wait for the service after a reload)

set -uo pipefail
umask 022

SCRIPT_VERSION="1.0.0"

# The script must be run as root
if [ "$EUID" -ne 0 ]; then
  echo "(X) Please run this script using sudo!"
  exit 1
fi

PHP_ETC="${UPT_PHP_ETC:-/etc/php}"
TMPFILES_DIR="${UPT_TMPFILES_DIR:-/etc/tmpfiles.d}"
POOL_TMP_BASE="${UPT_POOL_TMP_BASE:-/var/lib/php/tmp}"
BACKUP_BASE="${UPT_BACKUP_BASE:-/var/backups}"
RELOAD_WAIT="${UPT_RELOAD_WAIT:-10}"

usage() {
  echo "-------------------------------------------------------------------------------------------"
  echo "Usage: $0 [--apply] [--pool <POOL_NAME>] [--help]"
  echo "Example: $0 --pool scitemp            (preview for pool 'scitemp')"
  echo "         $0 --apply                   (update all pools after confirmation)"
  echo "-------------------------------------------------------------------------------------------"
  echo "(no option)         Preview only: show a diff of the planned changes per pool, write nothing."
  echo "--apply             Apply the changes (after a confirmation prompt)."
  echo "--pool <POOL_NAME>  Only handle this pool (name from the [section] line). Combinable with --apply."
  echo "--help              Show this help."
  echo "-------------------------------------------------------------------------------------------"
  echo "Give existing PHP-FPM pools (all $PHP_ETC/*/fpm/pool.d/*.conf) their own temporary directory."
  echo "- Create $TMPFILES_DIR/php-pool-<POOL>.conf with the rule"
  echo "  'd $POOL_TMP_BASE/<POOL> 0700 <USER> <GROUP> 10d' and run systemd-tmpfiles --create."
  echo "- Set php_admin_value[upload_tmp_dir] and php_admin_value[sys_temp_dir] in the pool file."
  echo "- Append the directory to an open_basedir that is set in the pool file."
  echo "- Back up the pool files to $BACKUP_BASE/php-pools-<TIMESTAMP>/ before changing them."
  echo "- Test each PHP-FPM version with php-fpm<VERSION> -t; restore its pool files on failure."
  echo "- Reload only PHP-FPM services that were running and whose test succeeded."
  echo "Pools that cannot be handled safely are skipped and listed at the end."
  echo "-------------------------------------------------------------------------------------------"
}

# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
APPLY=0
ONLY_POOL=""
POOL_GIVEN=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --apply)
      APPLY=1 ;;
    --pool)
      if [ "$#" -lt 2 ]; then
        echo "(X) Error: --pool requires a pool name."
        exit 1
      fi
      ONLY_POOL="$2"; POOL_GIVEN=1; shift ;;
    --pool=*)
      ONLY_POOL="${1#--pool=}"; POOL_GIVEN=1 ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "(X) Error: Unknown option '$1'."
      usage; exit 1 ;;
  esac
  shift
done

if [ "$POOL_GIVEN" -eq 1 ] && [[ ! "$ONLY_POOL" =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo "(X) Error: Invalid pool name '$ONLY_POOL'. Only letters, digits, '_' and '-' are allowed."
  exit 1
fi

# The base paths end up in config files and in the tmpfiles rule: keep them simple
for base_var in PHP_ETC TMPFILES_DIR POOL_TMP_BASE BACKUP_BASE; do
  if [[ ! "${!base_var}" =~ ^/[A-Za-z0-9._/-]*$ ]]; then
    echo "(X) Error: $base_var='${!base_var}' must be an absolute path without spaces or special characters."
    exit 1
  fi
done
if [[ ! "$RELOAD_WAIT" =~ ^[0-9]+$ ]]; then
  echo "(X) Error: UPT_RELOAD_WAIT must be a number of seconds."
  exit 1
fi

for cmd in diff stat getent id cmp mktemp systemctl systemd-tmpfiles; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "(X) Error: Required command '$cmd' not found."
    exit 1
  fi
done

WORK_DIR="$(mktemp -d)" || { echo "(X) Error: Could not create a temporary work directory."; exit 1; }
trap 'rm -rf "$WORK_DIR"' EXIT

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Trim leading and trailing whitespace of $1 into REPLY
trim() {
  local v="$1"
  v="${v#"${v%%[![:space:]]*}"}"
  v="${v%"${v##*[![:space:]]}"}"
  REPLY="$v"
}

# Value of the right-hand side of an ini line into REPLY
# (handles "double" and 'single' quotes and trailing ";" comments)
ini_value() {
  local v
  trim "$1"; v="$REPLY"
  if [[ "$v" == \"* ]]; then
    v="${v#\"}"; v="${v%%\"*}"
  elif [[ "$v" == \'* ]]; then
    v="${v#\'}"; v="${v%%\'*}"
  else
    v="${v%%;*}"
    trim "$v"; v="$REPLY"
  fi
  REPLY="$v"
}

# Normalise a path for comparisons: expand $pool, remove trailing slashes
norm_path() {
  local v="$1" pool="$2"
  v="${v//\$pool/$pool}"
  while [ "${#v}" -gt 1 ] && [[ "$v" == */ ]]; do v="${v%/}"; done
  REPLY="$v"
}

# Parse a pool file. Results in PF_* globals.
# Lines starting with ";" (after optional whitespace) are comments.
parse_pool_file() {
  local file="$1" line stripped key rhs n=0
  local re_section='^\[([^]]*)\][[:space:]]*$'
  PF_SECTIONS=0; PF_NAMES=(); PF_NAME=""; PF_USER=""; PF_GROUP=""; PF_CHROOT=0
  PF_TMP_KEYS=(); PF_TMP_VALS=(); PF_OBD_LNO=(); PF_OBD_VALS=()
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    line="${line%$'\r'}"
    stripped="${line#"${line%%[![:space:]]*}"}"
    [ -z "$stripped" ] && continue
    [[ "$stripped" == \;* ]] && continue
    if [[ "$stripped" =~ $re_section ]]; then
      PF_SECTIONS=$((PF_SECTIONS + 1))
      PF_NAME="${BASH_REMATCH[1]}"
      PF_NAMES+=("$PF_NAME")
      continue
    fi
    [[ "$stripped" == *=* ]] || continue
    key="${stripped%%=*}"
    key="${key//[[:space:]]/}"
    rhs="${stripped#*=}"
    case "$key" in
      user)
        ini_value "$rhs"; PF_USER="$REPLY" ;;
      group)
        ini_value "$rhs"; PF_GROUP="$REPLY" ;;
      chroot)
        PF_CHROOT=1 ;;
      php_value\[upload_tmp_dir\]|php_admin_value\[upload_tmp_dir\]|php_value\[sys_temp_dir\]|php_admin_value\[sys_temp_dir\])
        ini_value "$rhs"; PF_TMP_KEYS+=("$key"); PF_TMP_VALS+=("$REPLY") ;;
      php_value\[open_basedir\]|php_admin_value\[open_basedir\])
        ini_value "$rhs"; PF_OBD_LNO+=("$n"); PF_OBD_VALS+=("$REPLY") ;;
    esac
  done < "$file"
}

# Print "file:line: text" for every active, non-empty setting of KEY in an ini FILE
find_ini_setting() {
  local file="$1" wanted="$2" line stripped key n=0
  [ -r "$file" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1))
    line="${line%$'\r'}"
    stripped="${line#"${line%%[![:space:]]*}"}"
    [ -z "$stripped" ] && continue
    [[ "$stripped" == \;* ]] && continue
    [[ "$stripped" == *=* ]] || continue
    key="${stripped%%=*}"
    key="${key//[[:space:]]/}"
    [ "$key" = "$wanted" ] || continue
    ini_value "${stripped#*=}"
    [ -n "$REPLY" ] || continue
    printf '%s:%s: %s\n' "$file" "$n" "$stripped"
  done < "$file"
}

# Append a path to the value of an open_basedir line into REPLY.
# Keeps the key, spacing, quotes and a trailing comment unchanged.
obd_append_line() {
  local line="$1" add="$2" cr="" prefix rhs val suffix q="" trimmed
  local re_split='^([^=]*=[[:space:]]*)(.*)$'
  local re_dq='^"([^"]*)"(.*)$'
  local re_sq="^'([^']*)'(.*)\$"
  if [[ "$line" == *$'\r' ]]; then cr=$'\r'; line="${line%$'\r'}"; fi
  [[ "$line" =~ $re_split ]] || return 1
  prefix="${BASH_REMATCH[1]}"; rhs="${BASH_REMATCH[2]}"
  if [[ "$rhs" =~ $re_dq ]]; then
    q='"'; val="${BASH_REMATCH[1]}"; suffix="${BASH_REMATCH[2]}"
  elif [[ "$rhs" =~ $re_sq ]]; then
    q="'"; val="${BASH_REMATCH[1]}"; suffix="${BASH_REMATCH[2]}"
  else
    val="${rhs%%;*}"
    suffix="${rhs:${#val}}"
    trimmed="${val%"${val##*[![:space:]]}"}"
    suffix="${val:${#trimmed}}$suffix"
    val="$trimmed"
  fi
  if [[ "$val" == *: ]]; then val="$val$add"; else val="$val:$add"; fi
  REPLY="$prefix$q$val$q$suffix$cr"
}

# Check the pool temp directory. REPLY: ok | missing | notdir | wrong (<details>)
check_dir() {
  local dir="$1" uid="$2" gid="$3" st
  if [ -L "$dir" ] || { [ -e "$dir" ] && [ ! -d "$dir" ]; }; then
    REPLY="notdir"
  elif [ ! -e "$dir" ]; then
    REPLY="missing"
  else
    st="$(stat -c '%u:%g:%a' -- "$dir")"
    if [ "$st" = "$uid:$gid:700" ]; then
      REPLY="ok"
    else
      REPLY="wrong (owner $(stat -c '%U:%G' -- "$dir"), mode $(stat -c '%a' -- "$dir"))"
    fi
  fi
}

# Write NEW over DEST atomically, keeping owner and mode of DEST
replace_file_keep_attrs() {
  local src="$1" dest="$2" tmp attrs
  attrs="$(stat -c '%u:%g:%a' -- "$dest")" || return 1
  # Hidden name without .conf suffix, so php-fpm's include glob never picks it up
  tmp="$(mktemp "$(dirname -- "$dest")/.$(basename -- "$dest").upt.XXXXXX")" || return 1
  if cat -- "$src" > "$tmp" \
     && chown --reference="$dest" -- "$tmp" \
     && chmod --reference="$dest" -- "$tmp" \
     && mv -f -- "$tmp" "$dest"; then
    if cmp -s -- "$src" "$dest" && [ "$(stat -c '%u:%g:%a' -- "$dest")" = "$attrs" ]; then
      return 0
    fi
    echo "(X) Error: Verification of $dest failed after writing!"
    return 1
  fi
  rm -f -- "$tmp"
  return 1
}

# Status lists for the summary
CHANGED=()
CORRECT=()
SKIPPED=()
FAILED=()
WOULD_CHANGE=()

# ---------------------------------------------------------------------------
# 1. Discover and parse pool files
# ---------------------------------------------------------------------------
echo "=== Update PHP-FPM pools: own temporary directory (v$SCRIPT_VERSION) ==="
if [ "$APPLY" -eq 1 ]; then echo "Mode:      APPLY"; else echo "Mode:      PREVIEW (nothing is written)"; fi
echo "Pool:      ${ONLY_POOL:-all}"
echo "PHP-Etc:   $PHP_ETC"
echo "Tmpfiles:  $TMPFILES_DIR"
echo "Tmp-Base:  $POOL_TMP_BASE"
echo "Backups:   $BACKUP_BASE"
echo "========================================================================="

shopt -s nullglob
POOL_FILES=( "$PHP_ETC"/*/fpm/pool.d/*.conf )
shopt -u nullglob

if [ "${#POOL_FILES[@]}" -eq 0 ]; then
  echo "(X) Error: No pool files found under $PHP_ETC/*/fpm/pool.d/*.conf"
  exit 1
fi

# Per-pool data, indexed by a running number
P_FILE=(); P_VER=(); P_NAME=(); P_USER=(); P_GROUP=(); P_UID=(); P_GID=()
P_STATE=()          # pending | skip | failed | done
declare -A NAME_IDS=()

skip_file() { SKIPPED+=("$1: $2"); }

idx=0
for f in "${POOL_FILES[@]}"; do
  rel="${f#"$PHP_ETC"/}"
  ver="${rel%%/*}"

  if [ ! -r "$f" ]; then
    skip_file "$f" "file not readable"
    continue
  fi
  parse_pool_file "$f"

  # With --pool, ignore every file that does not contain that pool
  if [ -n "$ONLY_POOL" ]; then
    found=0
    for n in "${PF_NAMES[@]}"; do [ "$n" = "$ONLY_POOL" ] && found=1; done
    [ "$found" -eq 1 ] || continue
  fi

  if [ "$PF_SECTIONS" -eq 0 ]; then
    skip_file "$f" "no [pool] section found"; continue
  fi
  if [ "$PF_SECTIONS" -gt 1 ]; then
    skip_file "$f" "file contains several pools (${PF_NAMES[*]})"; continue
  fi
  label="$f [${PF_NAME}]"
  if [[ ! "$PF_NAME" =~ ^[A-Za-z0-9_-]+$ ]]; then
    skip_file "$label" "pool name contains characters other than letters, digits, '_' and '-'"; continue
  fi
  if [[ ! "$ver" =~ ^[0-9]+\.[0-9]+$ ]]; then
    skip_file "$label" "unexpected PHP version directory '$ver'"; continue
  fi
  if [ -L "$f" ]; then
    skip_file "$label" "pool file is a symbolic link"; continue
  fi
  if [ "$PF_CHROOT" -eq 1 ]; then
    skip_file "$label" "pool uses chroot"; continue
  fi
  if [ -z "$PF_USER" ]; then
    skip_file "$label" "no 'user' set"; continue
  fi
  user="${PF_USER//\$pool/$PF_NAME}"
  if ! getent passwd "$user" >/dev/null; then
    skip_file "$label" "user '$user' does not exist"; continue
  fi
  if [ -n "$PF_GROUP" ]; then
    group="${PF_GROUP//\$pool/$PF_NAME}"
  else
    group="$(id -gn -- "$user")"
  fi
  if ! getent group "$group" >/dev/null; then
    skip_file "$label" "group '$group' does not exist"; continue
  fi

  P_FILE[idx]="$f"; P_VER[idx]="$ver"; P_NAME[idx]="$PF_NAME"
  P_USER[idx]="$user"; P_GROUP[idx]="$group"
  P_UID[idx]="$(id -u -- "$user")"
  P_GID[idx]="$(getent group "$group" | cut -d: -f3)"
  P_STATE[idx]="pending"
  NAME_IDS["$PF_NAME"]+="$idx "
  idx=$((idx + 1))
done

if [ -n "$ONLY_POOL" ] && [ "$idx" -eq 0 ] && [ "${#SKIPPED[@]}" -eq 0 ]; then
  echo "(X) Error: Pool '$ONLY_POOL' not found in $PHP_ETC/*/fpm/pool.d/*.conf"
  exit 1
fi

# Mark all pools of a name as skipped
skip_name() {
  local name="$1" reason="$2" i
  for i in ${NAME_IDS[$name]}; do
    if [ "${P_STATE[i]}" = "pending" ]; then
      P_STATE[i]="skip"
      SKIPPED+=("${P_FILE[i]} [$name]: $reason")
    fi
  done
}

skip_pool() {
  local i="$1" reason="$2"
  P_STATE[i]="skip"
  SKIPPED+=("${P_FILE[i]} [${P_NAME[i]}]: $reason")
}

# ---------------------------------------------------------------------------
# 2. Consistency of pools with the same name (shared directory)
# ---------------------------------------------------------------------------
for name in "${!NAME_IDS[@]}"; do
  first=""; mismatch=0; dup=0
  declare -A seen_ver=()
  for i in ${NAME_IDS[$name]}; do
    if [ -z "$first" ]; then
      first="$i"
    elif [ "${P_USER[i]}" != "${P_USER[first]}" ] || [ "${P_GROUP[i]}" != "${P_GROUP[first]}" ]; then
      mismatch=1
    fi
    if [ -n "${seen_ver[${P_VER[i]}]:-}" ]; then dup=1; fi
    seen_ver[${P_VER[i]}]=1
  done
  unset seen_ver
  if [ "$mismatch" -eq 1 ]; then
    details=""
    for i in ${NAME_IDS[$name]}; do details+="PHP ${P_VER[i]}: ${P_USER[i]}:${P_GROUP[i]}; "; done
    skip_name "$name" "same pool name with different user/group in several PHP versions (${details%; })"
  elif [ "$dup" -eq 1 ]; then
    skip_name "$name" "pool name defined more than once within one PHP version"
  fi
done

# ---------------------------------------------------------------------------
# 3. Plan changes
# ---------------------------------------------------------------------------
declare -A CONF_ACTION=()   # name -> create | ok
declare -A DIR_ACTION=()    # name -> create | ok
declare -A RULE=()          # name -> tmpfiles rule
P_FILE_CHANGE=()            # idx -> 0 | 1

# tmpfiles configuration and directory, once per name
for name in "${!NAME_IDS[@]}"; do
  first=""
  for i in ${NAME_IDS[$name]}; do
    if [ "${P_STATE[i]}" = "pending" ]; then first="$i"; break; fi
  done
  [ -n "$first" ] || continue
  target="$POOL_TMP_BASE/$name"
  conf="$TMPFILES_DIR/php-pool-$name.conf"
  rule="d $target 0700 ${P_USER[first]} ${P_GROUP[first]} 10d"
  RULE[$name]="$rule"

  if [ -e "$conf" ] || [ -L "$conf" ]; then
    if [ -f "$conf" ] && [ ! -L "$conf" ] && [ "$(cat -- "$conf")" = "$rule" ]; then
      CONF_ACTION[$name]="ok"
    else
      skip_name "$name" "$conf exists with different content (expected: '$rule')"
      continue
    fi
  else
    CONF_ACTION[$name]="create"
  fi

  check_dir "$target" "${P_UID[first]}" "${P_GID[first]}"
  case "$REPLY" in
    ok)      DIR_ACTION[$name]="ok" ;;
    missing) DIR_ACTION[$name]="create" ;;
    notdir)  skip_name "$name" "$target exists but is not a directory (or is a symbolic link)" ;;
    *)       skip_name "$name" "$target already exists with unexpected $REPLY (expected ${P_USER[first]}:${P_GROUP[first]}, 700)" ;;
  esac
done

# Pool files
for ((i = 0; i < idx; i++)); do
  [ "${P_STATE[i]}" = "pending" ] || continue
  f="${P_FILE[i]}"; name="${P_NAME[i]}"; ver="${P_VER[i]}"
  target="$POOL_TMP_BASE/$name"
  parse_pool_file "$f"

  # upload_tmp_dir / sys_temp_dir
  need_upload=1; need_systemp=1; conflict=""
  for k in "${!PF_TMP_KEYS[@]}"; do
    norm_path "${PF_TMP_VALS[k]}" "$name"
    if [ "$REPLY" != "$target" ]; then
      conflict="${PF_TMP_KEYS[k]} is already set to '${PF_TMP_VALS[k]}'"
      break
    fi
    case "${PF_TMP_KEYS[k]}" in
      "php_admin_value[upload_tmp_dir]") need_upload=0 ;;
      "php_admin_value[sys_temp_dir]")   need_systemp=0 ;;
    esac
  done
  if [ -n "$conflict" ]; then skip_pool "$i" "$conflict"; continue; fi

  # open_basedir
  obd_lno=""
  if [ "${#PF_OBD_LNO[@]}" -gt 1 ]; then
    skip_pool "$i" "open_basedir is set more than once in the pool file"; continue
  elif [ "${#PF_OBD_LNO[@]}" -eq 1 ]; then
    if [ -z "${PF_OBD_VALS[0]}" ]; then
      skip_pool "$i" "open_basedir is set but empty in the pool file (appending would restrict the pool)"; continue
    fi
    present=0
    IFS=':' read -r -a obd_parts <<< "${PF_OBD_VALS[0]}"
    for p in "${obd_parts[@]}"; do
      norm_path "$p" "$name"
      [ "$REPLY" = "$target" ] && present=1
    done
    [ "$present" -eq 1 ] || obd_lno="${PF_OBD_LNO[0]}"
  else
    ini_hits="$( { find_ini_setting "$PHP_ETC/$ver/fpm/php.ini" open_basedir
                   for ini in "$PHP_ETC/$ver/fpm/conf.d/"*.ini; do
                     [ -e "$ini" ] && find_ini_setting "$ini" open_basedir
                   done; } | head -n 1)"
    if [ -n "$ini_hits" ]; then
      skip_pool "$i" "open_basedir not set in the pool file but set globally ($ini_hits)"; continue
    fi
  fi

  # Build the new pool file
  P_FILE_CHANGE[i]=0
  if [ "$need_upload" -eq 1 ] || [ "$need_systemp" -eq 1 ] || [ -n "$obd_lno" ]; then
    if ! command -v "php-fpm$ver" >/dev/null 2>&1; then
      skip_pool "$i" "php-fpm$ver not found, the configuration could not be tested"; continue
    fi
    cp -p -- "$f" "$WORK_DIR/orig_$i" || { skip_pool "$i" "could not read the pool file"; continue; }
    new="$WORK_DIR/new_$i"
    : > "$new"
    n=0; last_nl=1
    if [ -s "$f" ] && [ -n "$(tail -c 1 -- "$f")" ]; then last_nl=0; fi
    while IFS= read -r line || [ -n "$line" ]; do
      n=$((n + 1))
      if [ "$n" = "$obd_lno" ]; then
        obd_append_line "$line" "$target" || { echo "(X) Internal error at $f:$n"; exit 1; }
        line="$REPLY"
      fi
      printf '%s\n' "$line" >> "$new"
    done < "$f"
    if [ "$need_upload" -eq 1 ] || [ "$need_systemp" -eq 1 ]; then
      {
        echo "; Pool-specific temporary directory (added by update_pools_tmpdir.sh)"
        [ "$need_upload" -eq 1 ] && echo "php_admin_value[upload_tmp_dir] = $target"
        [ "$need_systemp" -eq 1 ] && echo "php_admin_value[sys_temp_dir] = $target"
      } >> "$new"
    elif [ "$last_nl" -eq 0 ]; then
      # Keep a missing newline at the end of the file
      truncate -s -1 -- "$new"
    fi
    P_FILE_CHANGE[i]=1
  fi
done

# ---------------------------------------------------------------------------
# 4. Show the plan (preview and before --apply)
# ---------------------------------------------------------------------------
declare -A SHOWN_NAME=()
ANY_CHANGE=0
for ((i = 0; i < idx; i++)); do
  [ "${P_STATE[i]}" = "pending" ] || continue
  f="${P_FILE[i]}"; name="${P_NAME[i]}"; ver="${P_VER[i]}"
  target="$POOL_TMP_BASE/$name"
  conf="$TMPFILES_DIR/php-pool-$name.conf"
  pool_changes=0
  [ "${P_FILE_CHANGE[i]}" -eq 1 ] && pool_changes=1
  if [ -z "${SHOWN_NAME[$name]:-}" ]; then
    [ "${CONF_ACTION[$name]}" = "create" ] && pool_changes=1
    [ "${DIR_ACTION[$name]}" = "create" ] && pool_changes=1
  fi
  label="$f [$name] (PHP $ver)"
  if [ "$pool_changes" -eq 0 ]; then
    P_STATE[i]="correct"
    CORRECT+=("$label")
    continue
  fi
  ANY_CHANGE=1
  WOULD_CHANGE+=("$label")
  echo ""
  echo "-> Pool '$name' (PHP $ver): $f"
  echo "   User/Group: ${P_USER[i]}:${P_GROUP[i]}   Temp dir: $target"
  if [ -z "${SHOWN_NAME[$name]:-}" ]; then
    if [ "${CONF_ACTION[$name]}" = "create" ]; then
      echo "(i) Create $conf:"
      echo "--- /dev/null"
      echo "+++ $conf"
      echo "+${RULE[$name]}"
    else
      echo "(i) $conf already exists with identical content."
    fi
    if [ "${DIR_ACTION[$name]}" = "create" ]; then
      echo "(i) Create $target via systemd-tmpfiles (owner ${P_USER[i]}:${P_GROUP[i]}, mode 0700)."
    else
      echo "(i) $target already exists with correct owner and mode."
    fi
    SHOWN_NAME[$name]=1
  else
    echo "(i) tmpfiles configuration and directory shared with the same pool of another PHP version."
  fi
  if [ "${P_FILE_CHANGE[i]}" -eq 1 ]; then
    diff -u --label "$f" --label "$f (new)" "$WORK_DIR/orig_$i" "$WORK_DIR/new_$i"
  else
    echo "(i) Pool file needs no changes."
  fi
done

# Summary output, shared by preview and apply
print_summary() {
  local entry
  echo ""
  echo "=== Summary ==="
  if [ "$APPLY" -eq 1 ]; then
    echo "Changed: ${#CHANGED[@]}"
    for entry in "${CHANGED[@]}"; do echo "  (ok) $entry"; done
  else
    echo "Would change: ${#WOULD_CHANGE[@]}"
    for entry in "${WOULD_CHANGE[@]}"; do echo "  -> $entry"; done
  fi
  echo "Already correct: ${#CORRECT[@]}"
  for entry in "${CORRECT[@]}"; do echo "  (ok) $entry"; done
  echo "Skipped: ${#SKIPPED[@]}"
  for entry in "${SKIPPED[@]}"; do echo "  (i) $entry"; done
  if [ "${#FAILED[@]}" -gt 0 ]; then
    echo "Failed: ${#FAILED[@]}"
    for entry in "${FAILED[@]}"; do echo "  (X) $entry"; done
  fi
  if [ -n "${BACKUP_DIR:-}" ]; then
    echo "Backup: $BACKUP_DIR"
  else
    echo "Backup: none (no pool file was changed)"
  fi

  # Global upload_tmp_dir entries are only reported, never changed
  local hits
  hits="$( { for ini in "$PHP_ETC"/*/fpm/php.ini "$PHP_ETC"/*/fpm/conf.d/*.ini; do
               [ -e "$ini" ] && find_ini_setting "$ini" upload_tmp_dir
             done; } )"
  if [ -n "$hits" ]; then
    echo ""
    echo "(i) Active global upload_tmp_dir entries found (not changed by this script):"
    echo "$hits" | sed 's/^/    /'
    echo "    Please comment them out by hand (prefix with ';') and reload PHP-FPM."
  fi
}

if [ "$APPLY" -eq 0 ]; then
  print_summary
  echo ""
  if [ "$ANY_CHANGE" -eq 1 ]; then
    echo "(i) Preview only. Run again with --apply to make these changes."
  else
    echo "(ok) Nothing to do."
  fi
  exit 0
fi

if [ "$ANY_CHANGE" -eq 0 ]; then
  print_summary
  echo ""
  echo "(ok) Nothing to do."
  exit 0
fi

# ---------------------------------------------------------------------------
# 5. Apply
# ---------------------------------------------------------------------------
echo ""
read -r -p "Apply the changes shown above? [y/N] " answer || answer=""
case "$answer" in
  y|Y|yes|YES) ;;
  *) echo "(i) Aborted. Nothing has been changed."; exit 1 ;;
esac

# Make sure nothing changed since the plan was made
for ((i = 0; i < idx; i++)); do
  [ "${P_STATE[i]}" = "pending" ] || continue
  if [ "${P_FILE_CHANGE[i]}" -eq 1 ] && ! cmp -s -- "$WORK_DIR/orig_$i" "${P_FILE[i]}"; then
    echo "(X) Error: ${P_FILE[i]} was modified during the run. Nothing has been changed."
    exit 1
  fi
done

# Remember which services are running before anything is changed
declare -A WAS_ACTIVE=()
declare -A VER_FILES=()     # version -> indexes with pool file changes
for ((i = 0; i < idx; i++)); do
  [ "${P_STATE[i]}" = "pending" ] && [ "${P_FILE_CHANGE[i]}" -eq 1 ] || continue
  VER_FILES[${P_VER[i]}]+="$i "
done
for ver in "${!VER_FILES[@]}"; do
  if systemctl is-active --quiet "php$ver-fpm"; then WAS_ACTIVE[$ver]=1; else WAS_ACTIVE[$ver]=0; fi
done

# Backup of all pool files that will be changed
BACKUP_DIR=""
if [ "${#VER_FILES[@]}" -gt 0 ]; then
  BACKUP_DIR="$BACKUP_BASE/php-pools-$(date +%Y%m%d-%H%M%S)"
  echo "-> Back up pool files to $BACKUP_DIR ..."
  if ! mkdir -p -- "$BACKUP_BASE" || ! mkdir -m 0700 -- "$BACKUP_DIR"; then
    echo "(X) Error: Could not create $BACKUP_DIR. Nothing has been changed."
    BACKUP_DIR=""
    exit 1
  fi
  for ver in "${!VER_FILES[@]}"; do
    for i in ${VER_FILES[$ver]}; do
      f="${P_FILE[i]}"
      # Keep the path structure; attributes are preserved for the file itself
      if ! mkdir -p -- "$BACKUP_DIR$(dirname -- "$f")" \
         || ! cp -a -- "$f" "$BACKUP_DIR$f" \
         || ! cmp -s -- "$f" "$BACKUP_DIR$f"; then
        echo "(X) Error: Backup of $f failed. Nothing has been changed."
        exit 1
      fi
    done
  done
  echo "(ok) Backup complete."
fi

# tmpfiles configuration and directories, once per name
declare -A NAME_FAILED=()
for name in "${!NAME_IDS[@]}"; do
  first=""
  for i in ${NAME_IDS[$name]}; do
    if [ "${P_STATE[i]}" = "pending" ]; then first="$i"; break; fi
  done
  [ -n "$first" ] || continue
  conf="$TMPFILES_DIR/php-pool-$name.conf"
  target="$POOL_TMP_BASE/$name"

  if [ "${CONF_ACTION[$name]}" = "create" ]; then
    echo "-> Create $conf ..."
    # noclobber: never overwrite a file that appeared in the meantime
    if ! ( set -C; printf '%s\n' "${RULE[$name]}" > "$conf" ) 2>/dev/null; then
      echo "(X) Error: Could not create $conf (or it appeared in the meantime)!"
      NAME_FAILED[$name]="could not create $conf"
      continue
    fi
    chmod 0644 -- "$conf"
  fi

  if [ "${DIR_ACTION[$name]}" = "create" ]; then
    echo "-> Create temporary directory $target ..."
    if ! systemd-tmpfiles --create "$conf"; then
      echo "(X) Error: systemd-tmpfiles could not process $conf!"
      NAME_FAILED[$name]="systemd-tmpfiles --create $conf failed"
      continue
    fi
  fi
  check_dir "$target" "${P_UID[first]}" "${P_GID[first]}"
  if [ "$REPLY" != "ok" ]; then
    echo "(X) Error: $target is not as expected ($REPLY)!"
    NAME_FAILED[$name]="$target not created correctly ($REPLY)"
    continue
  fi
  if [ "${DIR_ACTION[$name]}" = "create" ]; then
    echo "(ok) Temporary directory ready:"
    ls -ld -- "$target"
  fi
done

# Pool files
declare -A VER_WRITTEN=()   # version -> indexes actually written
for ((i = 0; i < idx; i++)); do
  [ "${P_STATE[i]}" = "pending" ] || continue
  name="${P_NAME[i]}"; f="${P_FILE[i]}"; ver="${P_VER[i]}"
  label="$f [$name] (PHP $ver)"
  if [ -n "${NAME_FAILED[$name]:-}" ]; then
    P_STATE[i]="failed"
    FAILED+=("$label: ${NAME_FAILED[$name]}; pool file not changed")
    continue
  fi
  if [ "${P_FILE_CHANGE[i]}" -eq 1 ]; then
    echo "-> Update $f ..."
    if ! replace_file_keep_attrs "$WORK_DIR/new_$i" "$f"; then
      echo "(X) Error: Could not write $f!"
      P_STATE[i]="failed"
      FAILED+=("$label: writing the pool file failed")
      # Make sure the original content is in place
      cmp -s -- "$BACKUP_DIR$f" "$f" || cp -a -- "$BACKUP_DIR$f" "$f"
      continue
    fi
    VER_WRITTEN[$ver]+="$i "
  else
    P_STATE[i]="done"
    CHANGED+=("$label (tmpfiles configuration/directory only)")
  fi
done

# Test and reload per PHP version
for ver in $(printf '%s\n' "${!VER_WRITTEN[@]}" | sort -V); do
  echo "-> Test the php$ver-fpm configuration ..."
  if test_out="$("php-fpm$ver" -t 2>&1)"; then
    echo "$test_out" | sed 's/^/   /'
    echo "(ok) Configuration test of php$ver-fpm successful."
    note=""
    if [ "${WAS_ACTIVE[$ver]}" -eq 1 ]; then
      echo "-> Reload php$ver-fpm ..."
      reload_ok=0
      if systemctl reload "php$ver-fpm"; then
        for ((w = 0; w <= RELOAD_WAIT; w++)); do
          if systemctl is-active --quiet "php$ver-fpm"; then reload_ok=1; break; fi
          sleep 1
        done
      fi
      if [ "$reload_ok" -eq 1 ]; then
        echo "(ok) php$ver-fpm reloaded and active."
        note="reloaded"
      else
        echo "(X) Error: php$ver-fpm is not active after the reload!"
        echo "=== Systemd status ==="
        systemctl status "php$ver-fpm.service" --no-pager
        note="RELOAD FAILED"
      fi
    else
      echo "(i) php$ver-fpm was not running. It is not started."
      note="service not running, not reloaded"
    fi
    for i in ${VER_WRITTEN[$ver]}; do
      label="${P_FILE[i]} [${P_NAME[i]}] (PHP $ver)"
      if [ "$note" = "RELOAD FAILED" ]; then
        P_STATE[i]="failed"
        FAILED+=("$label: changed, but php$ver-fpm is not active after the reload (backup: $BACKUP_DIR)")
      else
        P_STATE[i]="done"
        CHANGED+=("$label ($note)")
      fi
    done
  else
    echo "$test_out" | sed 's/^/   /'
    echo "(X) Error: The php$ver-fpm configuration test failed! Restore pool files of PHP $ver from backup ..."
    for i in ${VER_WRITTEN[$ver]}; do
      f="${P_FILE[i]}"
      label="$f [${P_NAME[i]}] (PHP $ver)"
      if replace_file_keep_attrs "$BACKUP_DIR$f" "$f"; then
        echo "(ok) Restored $f"
        FAILED+=("$label: php-fpm$ver -t failed; pool file restored from backup, service not reloaded (tmpfiles configuration and directory kept)")
      else
        echo "(X) Error: Could not restore $f from $BACKUP_DIR$f!"
        FAILED+=("$label: php-fpm$ver -t failed and RESTORE FAILED - restore $BACKUP_DIR$f by hand")
      fi
      P_STATE[i]="failed"
    done
    if restore_test="$("php-fpm$ver" -t 2>&1)"; then
      echo "(i) Configuration of php$ver-fpm is valid again after the restore."
    else
      echo "$restore_test" | sed 's/^/   /'
      echo "(X) Error: The php$ver-fpm configuration is still invalid after the restore - please check by hand!"
    fi
  fi
done

print_summary
echo ""
if [ "${#FAILED[@]}" -gt 0 ]; then
  echo "(X) Finished with errors."
  exit 1
fi
echo "=> Done!"
exit 0
