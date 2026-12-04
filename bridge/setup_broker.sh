#!/usr/bin/env bash
# setup_broker.sh — configurează Mosquitto pentru PulseGrid (parole + ACL-uri).
#
#   sudo bash setup_broker.sh
#
# creează:
#   /etc/mosquitto/pulsegrid.passwd   (utilizatorii: pulsegrid, bridge)
#   /etc/mosquitto/pulsegrid.acl      (copiat din acest folder)
#
# Parolele se introduc interactiv (nu rămân în istoricul shell).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v mosquitto_passwd >/dev/null 2>&1; then
  echo "Instalează brokerul: sudo apt install -y mosquitto mosquitto-clients" >&2
  exit 1
fi

sudo install -m 644 "$HERE/pulsegrid.acl" /etc/mosquitto/pulsegrid.acl
sudo install -m 644 "$HERE/pulsegrid-mosquitto.conf" /etc/mosquitto/conf.d/pulsegrid.conf

if [ ! -f /etc/mosquitto/pulsegrid.passwd ]; then
  echo "— creează parola pentru utilizatorul 'pulsegrid' (aplicația web) —"
  sudo mosquitto_passwd -c /etc/mosquitto/pulsegrid.passwd pulsegrid
else
  echo "— actualizează parola pentru utilizatorul 'pulsegrid' —"
  sudo mosquitto_passwd /etc/mosquitto/pulsegrid.passwd pulsegrid
fi

echo "— creează parola pentru utilizatorul 'bridge' (puntea de pe Pi) —"
sudo mosquitto_passwd /etc/mosquitto/pulsegrid.passwd bridge

sudo chmod 600 /etc/mosquitto/pulsegrid.passwd /etc/mosquitto/pulsegrid.acl

sudo systemctl restart mosquitto
sleep 1
sudo systemctl --no-pager --lines=5 status mosquitto || true

cat <<'EOF'

Gata. Verifică brokerul:

  # listenerul WebSocket (browser)
  mosquitto_sub -h 127.0.0.1 -p 9001 -u pulsegrid -P 'PAROLA' \
    -t 'pulsegrid/#' -v

  # din punte, config.json:
  #   "mqtt": { "host": "127.0.0.1", "port": 1883,
  #             "username": "bridge", "password": "PAROLA" }

  # în PulseGrid → menu → Conectivitate:
  #   MQTT Broker : ws://IP-UL-PUBLIC:9001
  #   utilizator  : pulsegrid   ·   parolă: cea de mai sus
EOF
