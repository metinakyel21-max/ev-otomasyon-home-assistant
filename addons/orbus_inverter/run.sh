#!/bin/sh
# The worker lives on the /share mount rather than inside the image, so it can
# be corrected without rebuilding the add-on on a Pi 3B.
set -e

WORKER=/share/orbus/inverter.py

echo "[orbus] starting; worker=${WORKER}"
if [ ! -f "${WORKER}" ]; then
    echo "[orbus] worker not found at ${WORKER} -- idling so the add-on stays up"
    while true; do sleep 3600; done
fi

exec python3 -u "${WORKER}"
