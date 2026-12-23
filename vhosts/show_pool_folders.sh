#!/bin/bash
#
# show_pool_folders.sh
#
# Show the PHP-FPM pool directories of all installed PHP versions, the pool
# temporary directories, the tmpfiles.d configurations and the users of the
# configured pools (or all users with --all-users).
# Read-only: nothing is changed.

# The script must be run as root
if [ "$EUID" -ne 0 ]; then
  echo "(X) Please run this script using sudo!"
  exit 1
fi

usage() {
  echo "-------------------------------------------------------------------------------------------"
  echo "Usage: $0 [--all-users] [--help]"
  echo "-------------------------------------------------------------------------------------------"
  echo "Show (read-only):"
  echo "- ls -l /etc/php/<x.y>/fpm/pool.d for every installed PHP version"
  echo "- ls -l /var/lib/php/tmp"
  echo "- ls -l /etc/tmpfiles.d"
  echo "- The users that run configured PHP-FPM pools ('user =' in the pool files)"
  echo ""
  echo "--all-users  List all users of the system instead (pool users show their pools)."
  echo "--help       Show this help."
  echo "-------------------------------------------------------------------------------------------"
}

ALL_USERS=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --all-users) ALL_USERS=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "(X) Error: Unknown option '$1'."; usage; exit 1 ;;
  esac
  shift
done

# Print a section header and list a directory
show_dir() {
  local dir="$1"
  echo ""
  echo "-> ls -l $dir"
  if [ -d "$dir" ]; then
    ls -l "$dir"
  else
    echo "(i) $dir does not exist."
  fi
}

# Print one table row for a passwd entry (fields separated by "|")
user_row() {
  local entry="$1" name uid gid home shell group
  IFS=: read -r name _ uid gid _ home shell <<< "$entry"
  group="$(getent group "$gid" | cut -d: -f1)"
  echo "$name|$uid|$gid|${group:-?}|$home|$shell|${POOLS_OF[$name]:-}"
}

echo "=== PHP-FPM pool folders ==="

# 1. Pool directories of all installed PHP versions
shopt -s nullglob
POOL_DIRS=( /etc/php/*/fpm/pool.d )
POOL_FILES=( /etc/php/*/fpm/pool.d/*.conf )
shopt -u nullglob

if [ "${#POOL_DIRS[@]}" -eq 0 ]; then
  echo ""
  echo "(i) No PHP-FPM installation found under /etc/php/*/fpm/pool.d"
else
  # Sort by version number (e.g. 8.10 after 8.4)
  while IFS= read -r dir; do
    show_dir "$dir"
  done < <(printf '%s\n' "${POOL_DIRS[@]}" | sort -V)
fi

# 2. Pool temporary directories
show_dir /var/lib/php/tmp

# 3. tmpfiles.d configurations
show_dir /etc/tmpfiles.d

# 4. Users: collect the pool users first (user -> "pool (version), ...")
declare -A POOLS_OF=()
if [ "${#POOL_FILES[@]}" -gt 0 ]; then
  while IFS=$'\t' read -r user pool file; do
    ver="${file#/etc/php/}"; ver="${ver%%/*}"
    POOLS_OF[$user]+="${POOLS_OF[$user]:+, }$pool ($ver)"
  done < <(awk '
    # Comment lines start with ";" and match none of the patterns below
    /^[[:space:]]*\[/ { p = $0; gsub(/[][[:space:]]/, "", p); next }
    /^[[:space:]]*user[[:space:]]*=/ {
      v = $0; sub(/^[^=]*=/, "", v); sub(/;.*/, "", v); gsub(/[[:space:]"]/, "", v)
      gsub(/\$pool/, p, v)
      print v "\t" p "\t" FILENAME
    }' "${POOL_FILES[@]}")
fi

echo ""
if [ "$ALL_USERS" -eq 1 ]; then
  echo "-> All users (getent passwd)"
  {
    echo "USER|UID|GID|PRIMARY_GROUP|HOME|SHELL|POOLS"
    while IFS= read -r entry; do
      user_row "$entry"
    done < <(getent passwd | sort -t: -k3,3n)
    # Pool users that do not exist on the system
    while IFS= read -r user; do
      [ -n "$user" ] || continue
      getent passwd "$user" >/dev/null || echo "$user|-|-|-|(user does not exist!)|-|${POOLS_OF[$user]}"
    done < <(printf '%s\n' "${!POOLS_OF[@]}" | sort)
  } | column -t -s'|'
elif [ "${#POOLS_OF[@]}" -eq 0 ]; then
  echo "-> Users of configured PHP-FPM pools"
  echo "(i) No pool with a 'user' setting found."
else
  echo "-> Users of configured PHP-FPM pools"
  {
    echo "USER|UID|GID|PRIMARY_GROUP|HOME|SHELL|POOLS"
    while IFS= read -r user; do
      if entry="$(getent passwd "$user")"; then
        user_row "$entry"
      else
        echo "$user|-|-|-|(user does not exist!)|-|${POOLS_OF[$user]}"
      fi
    done < <(printf '%s\n' "${!POOLS_OF[@]}" | sort)
  } | column -t -s'|'
fi

echo ""
echo "=> Done!"
