#!/usr/bin/env bash
set -euo pipefail

PLUGIN_REPOSITORY="crosmos-labs/hermes-crosmos"

if ! command -v hermes >/dev/null 2>&1; then
  printf 'ERROR: Hermes Agent is required. Install Hermes first.\n' >&2
  exit 1
fi

printf '%s\n' '-> Installing the Crosmos memory provider'
hermes plugins install "$PLUGIN_REPOSITORY"

printf '%s\n' '-> Configuring Crosmos'
hermes memory setup crosmos

printf '%s\n' 'OK: Start a new Hermes session to activate Crosmos memory.'
