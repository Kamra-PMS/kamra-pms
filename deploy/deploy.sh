#!/usr/bin/env bash
# Run over pinned SSH. Registry token is read from stdin, never an argument.
set -Eeuo pipefail
umask 077
stage="${1:?environment required}"
digest="${2:?image digest required}"
release_id="${3:?run ID required}"
[[ "$stage" = dev ]]
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$release_id" =~ ^[0-9]+-[0-9]+$ ]]

ROOT="/app/service/travigo-pms-dev"
INFRA="/app/infra/databases/travigo-pms-dev"
SECRET="$ROOT/config/.env.dev"
PUBLIC="$ROOT/compose.public.yaml"
repo="ghcr.io/champ6803/travigo-pms-dev"
site_header="travigo-pms-dev.travigo.tech"

set_kamra_image() {
  local env_file="$1"
  local image="$2"
  python3 - "$env_file" "$image" <<'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
image = sys.argv[2]
lines = path.read_text(encoding="utf-8").splitlines(True)
out = []
found = False
for line in lines:
    if line.startswith("KAMRA_IMAGE="):
        out.append("KAMRA_IMAGE=" + image + "\n")
        found = True
    else:
        out.append(line)
if not found:
    raise SystemExit("KAMRA_IMAGE missing in env file")
tmp = path.with_suffix(".tmp")
tmp.write_text("".join(out), encoding="utf-8")
tmp.chmod(0o600)
tmp.replace(path)
PY
}

test "$(hostname)" = "sv1.tourexpresscenter.com"
test -d "$ROOT" && test -d "$INFRA"
test -f "$SECRET" && test -r "$SECRET"
test -f "$ROOT/compose.yaml" && test -f "$INFRA/compose.yaml" && test -f "$PUBLIC"

cd "$ROOT"
exec 9>.deploy.lock
flock -w 600 9

compose_env=("PATH=$PATH" "HOME=$HOME")
for key in DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH XDG_RUNTIME_DIR; do
  if [[ -v "$key" ]]; then compose_env+=("$key=${!key}"); fi
done

compose() {
  env -i "${compose_env[@]}" "DOCKER_CONFIG=${DOCKER_CONFIG:-$HOME/.docker}" \
    docker compose --project-name travigo-pms-dev --env-file "$SECRET" \
      -f "$INFRA/compose.yaml" -f "$ROOT/compose.yaml" -f "$PUBLIC" "$@"
}

SITE="$(awk -F= '/^KAMRA_SITE=/{print substr($0,index($0,"=")+1); exit}' "$SECRET")"
[[ "$SITE" =~ ^[a-zA-Z0-9.-]+$ ]]

IFS= read -r token
test -n "$token"
registry_config="$(mktemp -d)"
export DOCKER_CONFIG="$registry_config"
snapshot=".releases/$release_id"
mkdir -p .releases
mkdir "$snapshot"
changed=false
old_image=""

cleanup() {
  status=$?
  trap - EXIT
  if [ "$status" -ne 0 ] && [ "$changed" = true ] && [ -n "$old_image" ]; then
    echo "Deployment failed; restoring previous image." >&2
    if set_kamra_image "$SECRET" "$old_image" \
      && compose up -d --pull never --no-build --force-recreate \
        backend websocket queue-short queue-long scheduler frontend; then
      echo "Rollback image restored." >&2
    else
      echo "Recovery failed; inspect $snapshot." >&2
    fi
  fi
  rm -rf -- "$registry_config"
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf '%s\n' "$token" | docker login ghcr.io -u champ6803 --password-stdin
unset token

image="$repo@$digest"
docker pull "$image"
new_image="$(docker image inspect --format '{{.Id}}' "$image")"
[[ "$new_image" =~ ^sha256:[0-9a-f]{64}$ ]]

old_image="$(awk -F= '/^KAMRA_IMAGE=/{print substr($0,index($0,"=")+1); exit}' "$SECRET")"
printf '%s\n' "$old_image" > "$snapshot/before.image"
printf '%s\n' "$new_image" > "$snapshot/deployed.image"
printf '%s\n' "$digest" > "$snapshot/digest"

echo "Backing up site before update…"
compose up -d --pull never --no-build db redis-cache redis-queue backend >/dev/null
for _ in $(seq 1 60); do
  if compose exec -T backend bench --site "$SITE" list-apps >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
if ! compose exec -T backend bench --site "$SITE" backup --with-files; then
  echo "backup failed — update aborted, running image untouched" >&2
  exit 1
fi

set_kamra_image "$SECRET" "$new_image"
changed=true

echo "Recreating app services on $new_image…"
compose up -d --pull never --no-build --force-recreate \
  backend websocket queue-short queue-long scheduler frontend

ok=false
for _ in $(seq 1 60); do
  if compose exec -T backend bench --site "$SITE" list-apps >/dev/null 2>&1; then
    ok=true
    break
  fi
  sleep 3
done
[[ "$ok" = true ]]

echo "Migrating…"
compose exec -T backend bench --site "$SITE" migrate
compose exec -T backend bench --site "$SITE" clear-cache

ok=false
for _ in $(seq 1 40); do
  if curl -fsS -o /tmp/travigo-pms-ping.json -H "Host: $site_header" http://127.0.0.1:3290/api/method/ping \
    && grep -Fq '"message":"pong"' /tmp/travigo-pms-ping.json; then
    ok=true
    break
  fi
  sleep 3
done
rm -f /tmp/travigo-pms-ping.json
[[ "$ok" = true ]]
echo "DEV_DEPLOY_SUCCESS $release_id $digest"
