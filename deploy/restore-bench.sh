#!/usr/bin/env bash
# Go back to a backup of a Kamra site. Run it on the server, from the frappe-bench root:
#
#   apps/kamra/deploy/restore-bench.sh <site>                  # list the backups and choose
#   apps/kamra/deploy/restore-bench.sh <site> <backup>         # name one, or give the path to a
#                                                              # *-database.sql.gz copied here
#
# Everything entered after that backup was taken is replaced: bookings, payments,
# folios. So the site as it is now is backed up first (sites/<site>/private/before-restore/),
# and comes back by itself if the restore fails.
#
# KAMRA_RESTORE_YES=1       skip the question (scripts)
# KAMRA_DB_ROOT_PASSWORD    the database root password; bench asks for it otherwise
set -euo pipefail

SITE="${1:-}"; PICK="${2:-}"
die() { echo "error: $*" >&2; exit 1; }
[[ "$SITE" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "usage: $0 <site> [backup]" >&2; exit 2; }
command -v bench >/dev/null || die "bench not on PATH (run from the frappe-bench root)"
[ -f "sites/$SITE/site_config.json" ] || die "no site $SITE here (run from the frappe-bench root)"
DIR="sites/$SITE/private/backups"

# --- choose ------------------------------------------------------------------
LIST=()
while IFS= read -r f; do LIST+=("$f"); done < <(find "$DIR" -maxdepth 1 \( -name '*-database.sql.gz' -o -name '*-database-enc.sql.gz' \) 2>/dev/null | sort -r)
if [ -z "$PICK" ]; then
  [ "${#LIST[@]}" -gt 0 ] || die "no backups in $DIR. Copy one there, or give the path to its *-database.sql.gz"
  echo "Backups of $SITE, newest first:"
  i=0
  for f in "${LIST[@]}"; do
    i=$((i + 1)); b="$(basename "$f")"
    files="database only"; for x in "${f%-database*}"-files*; do [ ! -f "$x" ] || files="with files"; done
    printf '  %2d) %s-%s-%s %s:%s   %s, %s\n' "$i" "${b:0:4}" "${b:4:2}" "${b:6:2}" "${b:9:2}" "${b:11:2}" "$(du -h "$f" | cut -f1 | tr -d ' ')" "$files"
  done
  read -r -p "Which one? [1-$i] " n
  [[ "$n" =~ ^[0-9]+$ ]] && [ "$n" -ge 1 ] && [ "$n" -le "$i" ] || die "nothing chosen, nothing changed"
  DB="${LIST[$((n - 1))]}"
elif [ -f "$PICK" ]; then DB="$PICK"
elif [ -f "$DIR/$(basename "$PICK")" ]; then DB="$DIR/$(basename "$PICK")"
else die "no backup $PICK (looked in $DIR too)"; fi
case "$DB" in *-database.sql.gz|*-database-enc.sql.gz) ;; *) die "$DB is not a *-database.sql.gz backup";; esac
[[ "$DB" == *-enc.sql.gz ]] || gzip -t "$DB" || die "$DB is damaged; nothing changed"

if [ "${KAMRA_RESTORE_YES:-}" != 1 ]; then
  echo
  echo "This puts $SITE back to $(basename "$DB")."
  echo "Bookings, payments and changes made after that backup will no longer be in Kamra."
  read -r -p "Type the site name to go ahead: " a
  [ "$a" = "$SITE" ] || die "not confirmed, nothing changed"
fi

# --- keep the chosen copy safe -------------------------------------------------
# Taking a backup makes Frappe delete local backups older than a day
# (keep_backups_for_hours), which could be the one just chosen: copy it out first.
# Full paths: bench resolves relative ones from sites/, not from here.
HOLD="$PWD/sites/$SITE/private/restore-$$"
NOW="$PWD/sites/$SITE/private/before-restore/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$HOLD" "$NOW"; chmod 700 "$HOLD" "sites/$SITE/private/before-restore"
trap 'rm -rf "$HOLD"' EXIT
STEM="${DB%-database*}"; ENC=""; [[ "$DB" == *-enc.sql.gz ]] && ENC=-enc
cp "$DB" "$HOLD/"
for kind in files private-files; do
  for ext in tar tgz; do [ ! -f "$STEM-$kind$ENC.$ext" ] || cp "$STEM-$kind$ENC.$ext" "$HOLD/"; done
done

# Passwords saved inside Kamra (email, payment gateway) are locked with the site's key.
CONF="$STEM-site_config_backup$ENC.json"
key() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("encryption_key") or "")' "$1" 2>/dev/null || true; }
if [ -z "$ENC" ] && [ -f "$CONF" ] && [ "$(key "$CONF")" != "$(key "sites/$SITE/site_config.json")" ]; then
  echo "note: this backup was made with another encryption_key. Copy it from $(basename "$CONF")" >&2
  echo "      into sites/$SITE/site_config.json afterwards, or enter the email and payment keys again." >&2
fi

flag() { python3 -c 'import json, sys; print(int(json.load(open(sys.argv[1])).get(sys.argv[2]) or 0))' "sites/$SITE/site_config.json" "$1"; }
WAS_CLOSED="$(flag maintenance_mode)"; WAS_PAUSED="$(flag pause_scheduler)"
reopen() {
  [ "$WAS_PAUSED" = 1 ] || bench --site "$SITE" scheduler resume >/dev/null || return 1
  [ "$WAS_CLOSED" = 1 ] || bench --site "$SITE" set-maintenance-mode off
}

restore_from() {  # restore_from <folder>: database, files, then this Kamra version's migrations
  local db f args=()
  db="$(find "$1" -maxdepth 1 -name '*-database*.sql.gz' | head -1)"; [ -n "$db" ] || return 1
  f="$(find "$1" -maxdepth 1 -name '*-files*' ! -name '*-private-files*' | head -1)"; [ -z "$f" ] || args+=(--with-public-files "$f")
  f="$(find "$1" -maxdepth 1 -name '*-private-files*' | head -1)"; [ -z "$f" ] || args+=(--with-private-files "$f")
  [ -z "${KAMRA_DB_ROOT_PASSWORD:-}" ] || args+=(--db-root-password "$KAMRA_DB_ROOT_PASSWORD")
  bench --site "$SITE" restore "$db" ${args[@]+"${args[@]}"} \
    && bench --site "$SITE" migrate && bench --site "$SITE" clear-cache
}

echo "[1/3] closing $SITE and backing up how it is now"
bench --site "$SITE" set-maintenance-mode on
if ! { bench --site "$SITE" scheduler pause && bench --site "$SITE" backup --with-files --backup-path "$NOW" \
       && [ -n "$(find "$NOW" -name '*-database*.sql.gz' -size +1k)" ]; }; then
  reopen || true
  die "could not back up the site as it is now, so nothing was restored"
fi

echo "[2/3] restoring $(basename "$DB")"
if ! restore_from "$HOLD"; then
  echo "The restore failed. Putting back the site as it was." >&2
  if restore_from "$NOW" && reopen; then die "$SITE is back as it was before you started"; fi
  die "$SITE is still closed. Its state from before the restore is in $NOW"
fi

echo "[3/3] opening $SITE"
reopen
echo "Done. $SITE is back to $(basename "$DB")."
echo "How it was before is in $NOW (delete it when you are sure; it holds guest data)."
