#!/usr/bin/env bash
# Start the compose bundle of a git ref, as the quickstart does, with the auth gate on.
#
#   start-bundle.sh <git ref> <directory to make> <TAI_VERSION>
#
# Reads from the environment: REPO_ROOT (the clone that holds the ref), PROJECT
# (the compose project name) and SCRATCH (the directory of the files `setup-token`
# and `postgres-password`).
set -euo pipefail

ref="$1"
checkout="$2"
version="$3"
bundle="${checkout}/compose"

mkdir "${checkout}"
git -C "${REPO_ROOT}" archive "${ref}" compose | tar -C "${checkout}" -xf -

mkdir "${bundle}/config"
{
  cat "${bundle}/manifest.example.yml"
  printf '\nlifecycle_modules:\n  - tai42_identity_redis.redis_api_key_provider\n'
} > "${bundle}/config/manifest.yml"
{
  cat "${bundle}/app.env.example"
  printf 'TAI_SETUP_TOKEN=%s\n' "$(cat "${SCRATCH}/setup-token")"
} > "${bundle}/config/.env"

# Compose takes the last value of a key the file sets twice.
{
  cat "${bundle}/.env.example"
  echo "TAI_VERSION=${version}"
  echo "POSTGRES_PASSWORD=$(cat "${SCRATCH}/postgres-password")"
  echo "ACCESS_CONTROL_ENABLE=true"
} > "${bundle}/.env"

docker compose -p "${PROJECT}" -f "${bundle}/docker-compose.yml" up -d --wait --wait-timeout 600
