#!/bin/sh
set -eu
[ "$#" -eq 0 ] || exit 78
unset DISTRIKT_PASSWORD DISTRIKT_DATA_DIR DISTRIKT_HOME_ASSISTANT DISTRIKT_HA_STATUS SUPERVISOR_TOKEN
export LTM_CHANNEL=beta PYTHONDONTWRITEBYTECODE=1
exec python3 -I /opt/distrikt/normal_private_beta.py
