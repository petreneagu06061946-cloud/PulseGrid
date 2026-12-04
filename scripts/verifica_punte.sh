#!/usr/bin/env bash
# Ruleaza testele puntei (decoder BLE, Modbus, Tuya) fara hardware.
set -e
cd "$(dirname "$0")/../bridge"
python3 tests/test_bridge.py
