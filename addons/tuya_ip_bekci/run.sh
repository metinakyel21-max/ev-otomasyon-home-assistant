#!/bin/sh
# Is betigi /share'de durur: duzeltme icin imaj yeniden derlenmez, eklentiyi restart etmek yeter.
WORKER=/share/tuya_ip_bekci/worker.py
echo "[tuya-ip-bekci] basliyor; worker=${WORKER}"
while true; do
  if [ -f "${WORKER}" ]; then
    python3 -u "${WORKER}"
    echo "[tuya-ip-bekci] worker cikti (rc=$?), 30 sn sonra yeniden"
  else
    echo "[tuya-ip-bekci] worker yok: ${WORKER}"
  fi
  sleep 30
done
