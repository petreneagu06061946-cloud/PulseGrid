#!/usr/bin/env python3
"""
pulsegrid_bridge.py — punte între hardware-ul nou și PulseGrid v34.

Rol: citește invertorul SANDISOLAR SD-PRO-48120WP-EU (SD-PRO-EU / Aohai),
bateria cu JK BMS și stația Feyree Type2 32A 7 kW, apoi publică starea pe
brokerul MQTT în formatul așteptat de PulseGrid (și, în paralel, în formatul
Solar Assistant, pentru compatibilitate).

Componente:
  1. Invertor   — Modbus RTU peste RS-485 (adaptor USB-RS485, /dev/ttyUSB0)
                   sau BLE (logger-ul Bluetooth al invertorului), sau Solarman V5
                   (stick Wi-Fi, port 8899) — selectabil din configurație.
  2. JK BMS     — Bluetooth LE (SOC, curent, tensiune).
  3. Feyree     — protocol Tuya local (Wi-Fi, fără cloud).
  4. MQTT       — paho-mqtt: publică telemetrie și execută comenzi din UI.
  5. HTTP       — API JSON simplu pe port 8080 (opțional, pentru depanare).

Instalare (Raspberry Pi OS Lite):
    sudo apt install -y python3-venv python3-pip bluetooth bluez
    python3 -m venv ~/pg_bridge/venv
    ~/pg_bridge/venv/bin/pip install pymodbus bleak tinytuya paho-mqtt pysolarmanv5

    cp pulsegrid_bridge.py /home/pi/pg_bridge/
    cp pulsegrid-bridge.service /etc/systemd/system/
    chmod +x /home/pi/pg_bridge/pulsegrid_bridge.py
    systemctl daemon-reload && systemctl enable --now pulsegrid-bridge

NOTĂ: registrul 186/178 din ghidul original NU se aplică acestui invertor.
Vezi sandisolar_map.py pentru harta corectă de registre.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, field
from typing import Any

import paho.mqtt.client as mqtt

try:
    from sandisolar_map import (
        CHARGE_PRIORITY_OPTIONS,
        INPUT_REGISTERS,
        INPUT_TO_TOPIC,
        SOURCE_PRIORITY_OPTIONS,
        decode,
        groups_for_read,
    )
except ImportError:  # pragma: no cover
    raise SystemExit("Lipsește sandisolar_map.py — pune-l lângă acest fișier.")

LOG = logging.getLogger("pg_bridge")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.environ.get("PGB_CONFIG", os.path.join(HERE, "config.json"))


# ==========================================================================
# CONFIGURARE
# ==========================================================================
DEFAULTS: dict[str, Any] = {
    "mqtt": {
        "host": "192.168.2.8",
        "port": 1883,
        "ws_port": 9001,
        "username": "",
        "password": "",
        "client_id": "pg_bridge",
        "publish_solar_assistant": True,
    },
    "inverter": {
        # "modbus_rtu" | "ble" | "solarman"
        "transport": "modbus_rtu",
        "port": "/dev/ttyUSB0",
        "baudrate": 9600,
        "slave_id": 1,
        # pentru transportul BLE
        "ble_logger_name": "",
        "ble_mac": "",
        # pentru transportul Solarman V5 (stick Wi-Fi)
        "solarman_ip": "",
        "solarman_serial": 0,
        "solarman_port": 8899,
        "poll_seconds": 5,
    },
    "jkbms": {
        "enabled": True,
        "mac": "",
        "char_uuid": "0000ffe1-0000-1000-8000-00805f9b34fb",
        "poll_seconds": 20,
    },
    "feyree": {
        "enabled": True,
        "device_id": "",
        "local_key": "",
        "ip": "",
        "version": 3.4,
        # "auto" detectează DP-ul de curent din DP 113 (Max16A/Max32A/...)
        "current_dp": "auto",
        "switch_dp": "auto",
        "power_dp": 109,
        "poll_seconds": 10,
    },
    "control": {
        "soc_start": 95,
        "soc_stop": 90,
        "safety_margin_w": 220,
        "grid_force_amps": 16,
        "min_amps": 6,
        "auto_control": True,
        "force_grid_file": "/tmp/pg_force_grid.flag",
    },
    "http": {"enabled": True, "port": 8080},
    "log_file": "/var/log/pulsegrid_bridge.log",
}


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = deep_merge(cfg, json.load(fh))
    return cfg


CFG = load_config()


# ==========================================================================
# INVERTOR — Modbus RTU pe RS-485
# ==========================================================================
class ModbusRTUReader:
    """Citire Modbus RTU de pe portul serial (adaptor USB-RS485)."""

    def __init__(self, cfg: dict):
        self.port = cfg.get("port", "/dev/ttyUSB0")
        self.baudrate = int(cfg.get("baudrate", 9600))
        self.slave_id = int(cfg.get("slave_id", 1))
        self._client = None

    def _connect(self):
        if self._client is not None and getattr(self._client, "connected", False):
            return self._client
        from pymodbus.client import ModbusSerialClient

        self._client = ModbusSerialClient(
            port=self.port,
            baudrate=self.baudrate,
            stopbits=1,
            bytesize=8,
            parity="N",
            timeout=2,
        )
        if not self._client.connect():
            raise ConnectionError(f"nu pot deschide {self.port}")
        return self._client

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    def _read(self, fc: int, address: int, count: int):
        cl = self._connect()
        if fc == 0x04:
            res = cl.read_input_registers(address=address, count=count, device_id=self.slave_id)
        else:
            res = cl.read_holding_registers(address=address, count=count, device_id=self.slave_id)
        if res is None or (not getattr(res, "isError", lambda: True)()):
            raise IOError(f"eroare Modbus la adresa {address}")
        return list(res.registers)

    def read_map(self, defs: dict, fc: int) -> dict[str, float]:
        out: dict[str, float] = {}
        for name, d in defs.items():
            try:
                regs = self._read(fc, d.address, d.count)
            except Exception as exc:
                LOG.debug("citire %s eșuată: %s", name, exc)
                continue
            out[name] = round(decode(regs, d.scale, d.signed), 3)
        return out

    def write_holding(self, name: str, value: int) -> bool:
        d = HOLDING_LOOKUP[name]
        cl = self._connect()
        res = cl.write_register(address=d.address, value=int(value), device_id=self.slave_id)
        if res is None or (not getattr(res, "isError", lambda: True)()):
            raise IOError(f"eroare la scrierea holding {name} ({d.address})")
        return True


try:
    from sandisolar_map import HOLDING_REGISTERS
except Exception:  # pragma: no cover
    HOLDING_REGISTERS = {}

HOLDING_LOOKUP = HOLDING_REGISTERS


class SolarmanReader:
    """Transport alternativ: stick Wi-Fi Solarman V5 (port 8899)."""

    def __init__(self, cfg: dict):
        self.ip = cfg.get("solarman_ip", "")
        self.serial = int(cfg.get("solarman_serial", 0))
        self.port = int(cfg.get("solarman_port", 8899))
        self._modbus = None

    def read_map(self, defs: dict, fc: int) -> dict[str, float]:
        from pysolarmanv5 import PySolarmanV5

        if self._modbus is None:
            self._modbus = PySolarmanV5(self.ip, self.serial, port=self.port, mb_slave_id=1)
        out: dict[str, float] = {}
        for name, d in defs.items():
            try:
                regs = self._modbus.read_holding_registers(
                    register_addr=d.address, quantity=d.count
                )
            except Exception as exc:
                LOG.debug("solarman %s eșuată: %s", name, exc)
                continue
            out[name] = round(decode(list(regs), d.scale, d.signed), 3)
        return out

    def write_holding(self, name: str, value: int) -> bool:
        raise NotImplementedError("scrierea prin Solarman V5 nu este implementată")


class BleInverterReader:
    """Transport alternativ: logger Bluetooth LE integrat în invertor.

    Protocolul BLE (cadrare criptată + CRC) este documentat în
    https://github.com/PiotrAuguscik/sandisolar-esp32 (MIT).
    Pentru o implementare Python completă folosește acel proiect (ESP32)
    sau https://github.com/tigersumy/MQTT-Sandisolar (ESPHome → MQTT).
    """

    def __init__(self, cfg: dict):
        self.logger_name = cfg.get("ble_logger_name", "")
        self.mac = cfg.get("ble_mac", "")

    def read_map(self, defs: dict, fc: int) -> dict[str, float]:
        raise NotImplementedError(
            "Transport BLE al invertorului nu este implementat în acest script.\n"
            "Folosește varianta ESP32/ESPHome (MQTT-Sandisolar) sau comută pe "
            "transport: modbus_rtu în config.json."
        )

    def write_holding(self, name: str, value: int) -> bool:
        raise NotImplementedError("scrierea prin BLE nu este implementată")


def make_inverter_reader(cfg: dict):
    kind = (cfg.get("transport") or "modbus_rtu").lower()
    if kind in ("rtu", "modbus_rtu", "rs485", "usb"):
        return ModbusRTUReader(cfg)
    if kind in ("solarman", "v5", "stick"):
        return SolarmanReader(cfg)
    if kind in ("ble", "bluetooth"):
        return BleInverterReader(cfg)
    raise ValueError(f"transport necunoscut: {kind}")


# ==========================================================================
# JK BMS — protocol Bluetooth LE (JK02)
# Referință: https://github.com/syssi/esphome-jk-bms (MIT, © 2025 syssi)
#
# Frame răspuns (cell info, tip 0x02): 300 de octeți
#   55 AA EB 90 | 02 | len(2) | payload… | AA 55 90 EB | CRC8
#   CRC8 = (suma bytes[0..298]) & 0xFF, comparat cu byte[299]
#
# Frame comandă (cerere cell info): 20 de octeți
#   AA 55 90 EB | 0x96 | 0x00 | val32 LE | … | CRC8
#
# Offset-uri în payload (varianta JK02 24S, offset 0):
#   118 → tensiune totală (4 octeți LE × 0,001 V)
#   126 → curent de încărcare (4 octeți LE cu semn × 0,001 A)
#   130 → temperatura senzor 1 (2 octeți LE cu semn × 0,1 °C)
#   132 → temperatura senzor 2 (2 octeți LE cu semn × 0,1 °C)
#   141 → SOC (1 octet, %)
#   142 → capacitate rămasă (4 octeți LE × 0,001 Ah)
#   146 → capacitate nominală (4 octeți LE × 0,001 Ah)
#   150 → nr. cicluri (4 octeți LE)
#   158 → SOH (1 octet, %)
# Varianta JK02 32S folosește aceleași câmpuri cu offset +32.
# ==========================================================================
JK_FRAME_PREAMBLE = b"\x55\xaa\xeb\x90"
JK_FRAME_TYPE_CELL_INFO = 0x02
JK_FRAME_SIZE = 300
JK_CELL_INFO_OFFSETS = (0, 32)  # JK02 24S (16S) și JK02 32S


def _crc8(data: bytes) -> int:
    return sum(data) & 0xFF


def jk_build_command(address: int = 0x96, value: int = 0x00, length: int = 0x00) -> bytes:
    """Construiește frame-ul de comandă JK BMS (20 de octeți)."""
    frame = bytearray(20)
    frame[0:4] = b"\xaa\x55\x90\xeb"
    frame[4] = address
    frame[5] = length
    frame[6:10] = value.to_bytes(4, "little")
    frame[19] = _crc8(bytes(frame[:19]))
    return bytes(frame)


JK_CMD_CELL_INFO = jk_build_command(0x96, 0x00, 0x00)


def jk_extract_frame(buf: bytearray) -> bytes | None:
    """Extrage din buffer un frame complet de cell info (cu CRC valid)."""
    start = buf.find(JK_FRAME_PREAMBLE)
    if start == -1:
        return None
    if len(buf) - start < JK_FRAME_SIZE:
        return None
    frame = bytes(buf[start:start + JK_FRAME_SIZE])
    if frame[4] != JK_FRAME_TYPE_CELL_INFO:
        return None
    if _crc8(frame[:JK_FRAME_SIZE - 1]) != frame[JK_FRAME_SIZE - 1]:
        return None
    del buf[:start + JK_FRAME_SIZE]  # frame consumat
    return frame


def jk_decode_cell_info(frame: bytes) -> dict[str, Any]:
    """Decodează frame-ul JK02 cell info în valori fizice."""
    if len(frame) < JK_FRAME_SIZE:
        return {}

    def le16(i: int) -> int:
        return int.from_bytes(frame[i:i + 2], "little", signed=False)

    def le16s(i: int) -> int:
        return int.from_bytes(frame[i:i + 2], "little", signed=True)

    def le32(i: int) -> int:
        return int.from_bytes(frame[i:i + 4], "little", signed=False)

    def le32s(i: int) -> int:
        return int.from_bytes(frame[i:i + 4], "little", signed=True)

    for off in JK_CELL_INFO_OFFSETS:
        soc = frame[141 + off]
        voltage = le32(118 + off) * 0.001
        # 48 V (16 celule) → între 30 și 70 V; BMS-ul de 24 celule ~ 57,6 V
        if not (30.0 <= voltage <= 75.0):
            continue
        if soc > 100:
            continue
        out = {
            "battery_soc": float(soc),
            "battery_voltage": round(voltage, 2),
            "battery_current": round(le32s(126 + off) * 0.001, 3),
            "battery_temp": round(le16s(130 + off) * 0.1, 1),
            "battery_temp2": round(le16s(132 + off) * 0.1, 1),
            "battery_cycles": float(le32(150 + off)),
            "battery_soh": float(frame[158 + off]),
            "battery_capacity": round(le32(146 + off) * 0.001, 1),
            "battery_remaining": round(le32(142 + off) * 0.001, 1),
            "balancing_current": round(le16s(138 + off) * 0.001, 3),
            "balancer_active": 1 if frame[140 + off] else 0,
            "bms_protocol": "JK02 BLE",
            "bms_offset": off,
            "cells": jk_decode_cells(frame, off),
        }
        return out
    return {}


def jk_decode_cells(frame: bytes, off: int = 0) -> list[dict[str, Any]]:
    """Tensiunea și rezistența internă a fiecărei celule din frame-ul JK02.

    Layout (varianta JK02 24S, offset=0):
      byte 6 + i*2   → tensiunea celulei i+1  (uint16 LE, 0.001 V)
      byte 64 + i*2  → rezistența celulei i+1   (uint16 LE, 0.001 Ω)
    Varianta JK02 32S (off=32) are 32 de celule; rezistențele încep cu +16.
    Celulele dezactivate au tensiune 0 și sunt ignorate.
    """
    if len(frame) < JK_FRAME_SIZE:
        return []
    n_cells = 32 if off >= 32 else 24
    res_base = 64 + (16 if off >= 32 else 0)
    out: list[dict[str, Any]] = []
    for i in range(n_cells):
        voltage = int.from_bytes(frame[6 + i * 2:8 + i * 2], "little") * 0.001
        if voltage <= 0:
            continue
        resistance = int.from_bytes(frame[res_base + i * 2:res_base + i * 2 + 2], "little") * 0.001
        out.append({
            "index": i + 1,
            "voltage": round(voltage, 3),
            "resistance": round(resistance, 4),
        })
    return out


# ==========================================================================
# JK BMS — Bluetooth LE
# ==========================================================================
class JkBmsReader:
    """Citește SOC-ul și câțiva parametri din JK BMS peste Bluetooth LE."""

    def __init__(self, cfg: dict):
        self.mac = cfg.get("mac", "")
        self.char_uuid = cfg.get("char_uuid", "0000ffe1-0000-1000-8000-00805f9b34fb")
        self._values: dict[str, float] = {}
        self._task: asyncio.Task | None = None
        self._client = None
        self.connected = False
        self.last_scan: list[dict[str, Any]] = []
        self.scanning = False
        self.on_change = None  # callback: (event, payload)

    # --- scanare BLE (din interfață) --------------------------------------
    async def scan(self, duration: float = 10.0) -> list[dict[str, Any]]:
        """Caută dispozitivele BLE din jur și întoarce lista (pentru UI)."""
        from bleak import BleakScanner

        self.scanning = True
        self._notify("scan_state", "scanning")
        try:
            found = await BleakScanner.discover(timeout=float(duration))
            devices = []
            for d in found:
                rssi = getattr(d, "rssi", None)
                devices.append({
                    "address": d.address,
                    "name": d.name or "",
                    "rssi": int(rssi) if rssi is not None else None,
                })
            # cele mai puternice semnale prima
            devices.sort(key=lambda x: (x["rssi"] is None, -(x["rssi"] or -999)))
            self.last_scan = devices
            self._notify("scan_state", "done")
            self._notify("devices", devices)
            # auto-conectare: dacă nu e setat un MAC, luăm primul BMS JK
            if self.cfg.get("auto_connect", True) and not self.mac:
                cand = next((d for d in devices
                             if str(d.get("name") or "").upper().startswith("JK")), None)
                if cand and cand.get("address"):
                    LOG.info("auto-conectare la BMS: %s", cand["address"])
                    self.set_target(cand["address"])
            return devices
        except Exception as exc:
            LOG.warning("scanare BLE eșuată: %s", exc)
            self.scanning = False
            self._notify("scan_state", "error")
            raise
        finally:
            self.scanning = False

    def _notify(self, event: str, payload: Any):
        if self.on_change:
            try:
                self.on_change(event, payload)
            except Exception as exc:
                LOG.debug("callback BLE: %s", exc)

    def set_target(self, mac: str) -> bool:
        """Schimbă BMS-ul țintă și reîncepe sesiunea BLE persistentă."""
        mac = (mac or "").strip().upper()
        if not mac:
            return False
        self.mac = mac
        self._values.clear()
        self.connected = False
        # oprește taskul curent; _runner va relua cu noua adresă
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = asyncio.create_task(self._runner())
        self._notify("mac", mac)
        LOG.info("JK BMS: țintă nouă %s", mac)
        return True

    # --- conexiune persistentă -------------------------------------------
    # JK BMS-ul acceptă UN SINGUR client BLE odată. Dacă puntea se
    # reconectează la fiecare ciclu, intră în luptă cu aplicația telefonului.
    # De aceea ținem o conexiune permanentă și re-cerem cadranul periodic.
    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._runner())
        return self._task

    async def _runner(self):
        from bleak import BleakClient

        while True:
            if not self.mac:
                await asyncio.sleep(5)
                continue
            try:
                async with BleakClient(self.mac, timeout=20.0) as client:
                    self._client = client
                    buf = bytearray()

                    def on_notify(sender, data):
                        buf.extend(data)
                        frame = jk_extract_frame(buf)
                        if frame is None:
                            return
                        decoded = jk_decode_cell_info(frame)
                        if decoded:
                            self._values.update(decoded)

                    await client.start_notify(self.char_uuid, on_notify)
                    await client.write_gatt_char(self.char_uuid, JK_CMD_CELL_INFO)
                    self.connected = True
                    self._notify("connected", True)
                    LOG.info("JK BMS conectat pe Bluetooth LE (%s)", self.mac)
                    while self._client is client:
                        await asyncio.sleep(10)
                        # BMS-ul trimite cadranul la cerere — re-cerem la 10 s
                        try:
                            await client.write_gatt_char(self.char_uuid, JK_CMD_CELL_INFO)
                        except Exception:
                            break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                LOG.warning("JK BMS BLE: %s", exc)
            finally:
                if self.connected:
                    self.connected = False
                    self._notify("connected", False)
                self._client = None
            await asyncio.sleep(10)

    def read(self) -> dict[str, float]:
        """Ultimele valori citite (fără I/O — citirea rulează în taskul BLE)."""
        return dict(self._values)


# ==========================================================================
# FEYREE — protocol Tuya local
# ==========================================================================
# Maparea DP-urilor pentru familia Feyree / Kolanky / Absina (schemă Tuya local).
# Sursă: https://github.com/evcc-io/evcc/blob/master/charger/tuya-feyree.go
#        https://github.com/make-all/tuya-local (feyree_ev_charger.yaml)
FEYREE_DP = {
    "work_state": 3,
    "fault": 10,
    "work_mode": 14,
    "balance_energy": 15,
    "clear_energy": 16,
    "switch": 18,
    "system_version": 23,
    "charge_energy_once": 25,
    "online_state": 27,
    "device_state": 101,
    "voltage": 102,
    "voltage_l2": 103,
    "voltage_l3": 104,
    "current": 105,
    "current_l2": 106,
    "current_l3": 107,
    "phase": 108,
    "power": 109,
    "temp": 110,
    "temp2": 111,
    "session_energy": 112,
    "max_set": 113,
    "set_16a": 114,
    "set_32a": 115,
    "set_40a": 116,
    "set_50a": 117,
    "delay_time": 118,
    "define_time": 119,
    "ctime": 120,
    "charging_time": 121,
    "require_rfid": 122,
    "rfid": 123,
    "operation": 124,
}

CURRENT_DP_BY_MAX = {
    "Max16A": ("set_16a", 6, 16),
    "Max32A": ("set_32a", 6, 32),
    "Max40A": ("set_40a", 8, 40),
    "Max50A": ("set_50a", 8, 50),
}

FEYREE_STATES = {
    "no_connet": "Fără vehicul",
    "no_connect": "Fără vehicul",
    "connect": "Conectat",
    "charing": "Încarcă",
    "charging": "Încarcă",
    "wait_rfid": "Așteaptă RFID",
    "finish": "Finalizat",
    "wait_charing": "În așteptare",
    "error": "Eroare",
}


class Feyree:
    """Client Tuya local pentru stația Feyree."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.device_id = cfg.get("device_id", "")
        self.local_key = cfg.get("local_key", "")
        self.ip = cfg.get("ip", "")
        self.version = cfg.get("version", 3.4)
        self._dev = None
        self._current_dp: str | None = None
        self._switch_dp: int | None = None
        self._dps: dict[str, Any] = {}

    # --- infrastructură Tuya -------------------------------------------
    def _device(self):
        import tinytuya

        if self._dev is None:
            self._dev = tinytuya.OutletDevice(
                dev_id=self.device_id,
                address=self.ip,
                local_key=self.local_key,
                version=self.version,
            )
            self._dev.set_socketTimeout(8)
        return self._dev

    def _dps_values(self) -> dict[str, Any]:
        status = self._device().status()
        dps = status.get("dps", {}) if isinstance(status, dict) else {}
        self._dps = {str(k): v for k, v in dps.items()}
        return self._dps

    def set_dp(self, dp: int, value: Any) -> None:
        self._device().set_value(dp, value)

    # --- detecție automată a DP-urilor ---------------------------------
    def detect(self) -> dict[str, Any]:
        """Identifică DP-ul de curent și DP-ul de pornire/oprire."""
        dps = self._dps_values()
        info: dict[str, Any] = {"dps_count": len(dps)}

        max_set = str(dps.get(str(FEYREE_DP["max_set"]), ""))
        if max_set in CURRENT_DP_BY_MAX:
            self._current_dp = CURRENT_DP_BY_MAX[max_set][0]
            info["max_set"] = max_set
            info["current_dp"] = self._current_dp
        else:
            # Fallback: primul DP de curent prezent și scriibil în interval
            for name in ("set_32a", "set_16a", "set_40a", "set_50a"):
                dp = FEYREE_DP[name]
                if str(dp) in dps:
                    self._current_dp = name
                    info["current_dp"] = name
                    break
        if not self._current_dp:
            # Layout AFYEEV (DP 4 = treapta de curent)
            if "4" in dps:
                self._current_dp = "afyeev_4"
                info["current_dp"] = "afyeev_4"

        # DP de pornire/oprire: preferăm 124 (ChargingOperation), apoi 18, apoi 112
        for dp in (124, 18, 112):
            if str(dp) in dps:
                self._switch_dp = dp
                break
        info["switch_dp"] = self._switch_dp
        info["dp_keys"] = sorted(dps.keys(), key=lambda x: int(x))
        return info

    # --- citire stare ---------------------------------------------------
    def read(self) -> dict[str, Any]:
        if not (self.device_id and self.local_key and self.ip):
            return {}
        dps = self._dps_values()
        if not self._current_dp or self._switch_dp is None:
            self.detect()

        def num(dp: int, scale: float = 1.0, default: float = 0.0) -> float:
            raw = dps.get(str(dp))
            if raw is None:
                return default
            try:
                return round(float(raw) * scale, 3)
            except (TypeError, ValueError):
                return default

        state_raw = dps.get(str(FEYREE_DP["device_state"])) or dps.get(str(FEYREE_DP["work_state"])) or ""
        state = str(state_raw)

        charging = state in ("charing", "charging") or str(dps.get(str(FEYREE_DP["work_state"]), "")) == "charger_charging"
        setpoint = None
        if self._current_dp == "afyeev_4":
            setpoint = num(4, 1.0)
        elif self._current_dp:
            setpoint = num(FEYREE_DP[self._current_dp], 1.0)

        # DP 124 = ChargingOperation (OpenCharging / CloseCharging / WaitOperation)
        op = str(dps.get("124", ""))
        sw_dp = self._switch_dp or 18
        switch_on = bool(dps.get(str(sw_dp), False))
        if op:
            switch_on = op == "OpenCharging"

        return {
            "state": state,
            "state_label": FEYREE_STATES.get(state, state or "necunoscut"),
            "charging": charging,
            "on": switch_on,
            "power": num(FEYREE_DP["power"], 100.0),          # DP 109: 0.1 kW -> W (×100)
            "voltage": num(FEYREE_DP["voltage"], 1.0),
            "current": num(FEYREE_DP["current"], 0.1),        # DP 105: 0.1 A -> A (×0.1)
            "session_energy": num(FEYREE_DP["session_energy"], 0.1),   # DP 112: 0.1 kWh
            "last_charge_energy": num(FEYREE_DP["charge_energy_once"], 0.01),
            "balance_energy": num(FEYREE_DP["balance_energy"], 0.001),
            "temp": num(FEYREE_DP["temp"], 0.1),
            "charging_time": num(FEYREE_DP["charging_time"], 0.1),
            "setpoint": setpoint,
            "max_set": str(dps.get(str(FEYREE_DP["max_set"]), "")),
            "operation": op,
            "fault": num(FEYREE_DP["fault"], 1.0),
            "online": str(dps.get(str(FEYREE_DP["online_state"]), "")) != "offline",
            "work_mode": str(dps.get(str(FEYREE_DP["work_mode"]), "")),
            "phase": str(dps.get(str(FEYREE_DP["phase"]), "")),
            "version": str(dps.get(str(FEYREE_DP["system_version"]), "")),
        }

    # --- comenzi --------------------------------------------------------
    def set_current(self, amps: int) -> bool:
        if self._current_dp == "afyeev_4":
            self.set_dp(4, int(amps))
            return True
        if not self._current_dp:
            self.detect()
            if not self._current_dp:
                raise RuntimeError("nu s-a detectat DP-ul de curent (rulează discover_feyree.py)")
        dp = FEYREE_DP[self._current_dp]
        self.set_dp(dp, int(amps))
        return True

    def set_switch(self, on: bool) -> bool:
        if self._switch_dp is None:
            self.detect()
        dp = self._switch_dp or 18
        if dp == 124:
            self.set_dp(124, "OpenCharging" if on else "CloseCharging")
        else:
            self.set_dp(dp, bool(on))
        return True

    def set_mode(self, mode: str) -> bool:
        """'solar' = doar surplus (oprire automată), 'grid' = permite rețeaua."""
        dp = FEYREE_DP["delay_time"]  # reutilizat doar ca sanity-check de existență DP
        if str(dp) not in self._dps:
            self._dps_values()
        # Modul de funcționare al stației: charge_now (imediat) / charge_delay (delay)
        # Pentru "doar surplus" păstrăm charge_now și controlul rămâne în bridge.
        self.set_dp(FEYREE_DP["work_mode"], "charge_now")
        return True


# ==========================================================================
# LOGICA DE CONTROL (surplus solar)
# ==========================================================================
@dataclass
class ControlConfig:
    soc_start: int = 95
    soc_stop: int = 90
    safety_margin_w: int = 220
    grid_force_amps: int = 16
    min_amps: int = 6
    auto_control: bool = True
    force_grid_file: str = "/tmp/pg_force_grid.flag"


AMP_STEPS = [32, 25, 20, 16, 13, 10, 8, 6]

# mapare numele brute din hartă -> nume canonice (aceleași ca în PulseGrid)
RAW_TO_CANON = {
    "pv_power_total": "pv_power",
    "inverter_output_active_power": "load_power",
    "inverter_output_apparent_power": "load_apparent_power",
    "fault_main_code": "fault_code",
    "warning_main": "warning_code",
    "grid_in_energy_today": "grid_import_today",
    "grid_out_energy_today": "grid_export_today",
    "battery_charge_energy_today": "battery_charge_today",
    "battery_discharge_energy_today": "battery_discharge_today",
    "max_rated_power": "inverter_rated_power",
}

# cheile publicate pe MQTT pentru invertor
PUBLISH_KEYS = (
    "pv_power", "pv1_voltage", "pv1_current", "pv1_power",
    "pv2_voltage", "pv2_current", "pv2_power",
    "battery_voltage", "battery_soc", "battery_current", "battery_power",
    "battery_temp", "battery_soh", "battery_cycles", "battery_status",
    "grid_voltage", "grid_current", "grid_frequency", "grid_power",
    "load_power", "eps_power", "eps_voltage", "eps_current",
    "temperature", "ambient_temperature",
    "inverter_status", "fault_code", "warning_code",
    "inverter_ac_voltage", "inverter_ac_current",
    "pv_energy_today", "pv_energy_total",
    "grid_import_today", "grid_export_today",
    "battery_charge_today", "battery_discharge_today",
    "charge_priority", "source_priority",
    "sec_eps_on_soc", "sec_eps_off_soc",
    "on_grid_recovery_soc", "off_grid_recovery_soc",
)


def pick_amps(surplus_w: float, margin_w: int, min_amps: int = 6) -> int:
    for amps in AMP_STEPS:
        if amps < min_amps:
            continue
        if surplus_w >= amps * 230 + margin_w:
            return amps
    return 0


# ==========================================================================
# BRIDGE
# ==========================================================================
class Bridge:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.ccfg = ControlConfig(**cfg.get("control", {}))
        self.mcfg = cfg.get("mqtt", {})
        self.state: dict[str, Any] = {
            "inverter": {},
            "ev": {},
            "bms": {},
            "control": {},
            "meta": {},
        }
        self.inverter = make_inverter_reader(cfg.get("inverter", {}))
        self.jkbms = JkBmsReader(cfg.get("jkbms", {}))
        self.jkbms.on_change = self._on_bms_event
        self.feyree = Feyree(cfg.get("feyree", {}))
        self.client: mqtt.Client | None = None
        self.loop_ref: dict[str, Any] = {}
        self.force_grid = False
        self.last_publish = 0.0

    # ----------------------------------------------------------- MQTT
    def mqtt_connect(self):
        host = self.mcfg.get("host", "")
        port = int(self.mcfg.get("port", 1883))
        cid = f"{self.mcfg.get('client_id', 'pg_bridge')}-{int(time.time()) % 100000}"

        try:
            self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
        except AttributeError:  # paho-mqtt < 2.0
            self.client = mqtt.Client(client_id=cid)

        user = self.mcfg.get("username") or ""
        pwd = self.mcfg.get("password") or ""
        if user:
            self.client.username_pw_set(user, pwd)
        self.client.will_set("pulsegrid/status/bridge", "offline", qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect(host, port, keepalive=60)
        self.client.loop_start()
        LOG.info("MQTT conectat la %s:%s", host, port)

    def _on_connect(self, client, userdata, flags, reason_code=0, properties=None):
        LOG.info("MQTT conectat (%s)", reason_code)
        client.publish("pulsegrid/status/bridge", "online", qos=1, retain=True)
        client.subscribe("pulsegrid/cmd/#", qos=0)
        LOG.info("abonat la pulsegrid/cmd/#")

    def publish(self, topic: str, value: Any, retain: bool = False):
        if not self.client:
            return
        payload = json.dumps({"value": value, "ts": int(time.time() * 1000)})
        self.client.publish(topic, payload, qos=0, retain=retain)

    def publish_state(self):
        inv = self.state.get("inverter", {})
        for key in PUBLISH_KEYS:
            if key in inv and inv[key] is not None:
                self.publish(f"pulsegrid/inverter/{key}/state", inv[key])

        ev = self.state.get("ev", {})
        for key, value in ev.items():
            self.publish(f"pulsegrid/ev/{key}/state", value)

        bms = self.state.get("bms", {})
        for key, value in bms.items():
            self.publish(f"pulsegrid/bms/{key}/state", value)

        # compatibilitate Solar Assistant
        if self.mcfg.get("publish_solar_assistant", True):
            sa_inv = {
                "pv_power": inv.get("pv_power"),
                "pv_voltage_1": inv.get("pv1_voltage"),
                "pv_voltage_2": inv.get("pv2_voltage"),
                "pv_current_1": inv.get("pv1_current"),
                "pv_current_2": inv.get("pv2_current"),
                "load_power": inv.get("load_power"),
                "ac_output_power": inv.get("load_power"),
                "load_percentage": None,
                "temperature": inv.get("temperature"),
                "inverter_status": inv.get("inverter_status"),
                "fault_code": inv.get("fault_code"),
                "warning_code": inv.get("warning_code"),
            }
            for key, value in sa_inv.items():
                if value is not None:
                    self.publish(f"solar_assistant/inverter_1/{key}/state", value)

            sa_bat = {
                "battery_voltage": inv.get("battery_voltage"),
                "battery_soc": inv.get("battery_soc"),
                "battery_current": inv.get("battery_current"),
                "battery_power": inv.get("battery_power"),
                "battery_temp": inv.get("battery_temp"),
            }
            for key, value in sa_bat.items():
                if value is not None:
                    self.publish(f"solar_assistant/battery_1/{key}/state", value)

            sa_grid = {
                "grid_power": inv.get("grid_power"),
                "grid_voltage": inv.get("grid_voltage"),
                "grid_current": inv.get("grid_current"),
                "grid_frequency": inv.get("grid_frequency"),
            }
            for key, value in sa_grid.items():
                if value is not None:
                    self.publish(f"solar_assistant/grid/{key}/state", value)

        ctl = self.state.get("control", {})
        for key, value in ctl.items():
            self.publish(f"pulsegrid/control/{key}/state", value)

        self.publish("pulsegrid/meta/bridge", {
            "transport": self.cfg.get("inverter", {}).get("transport"),
            "model": "SANDISOLAR SD-PRO-48120WP-EU",
            "charger": "Feyree Type2 32A 7kW",
        }, retain=True)

    # ----------------------------------------------------------- BMS BLE
    def _on_bms_event(self, event: str, payload: Any):
        """Evenimente din sesiunea BLE a BMS-ului → publicate pe MQTT."""
        if event == "connected":
            self.publish("pulsegrid/bms/connected/state", 1 if payload else 0)
        elif event == "devices":
            self.publish("pulsegrid/bms/devices/state", payload)
        elif event == "scan_state":
            self.publish("pulsegrid/bms/scan_state/state", payload)
        elif event == "mac":
            self.publish("pulsegrid/bms/mac/state", payload)

    # ----------------------------------------------------------- comenzi
    def _on_message(self, client, userdata, msg):
        topic = msg.topic
        if not topic.startswith("pulsegrid/cmd/"):
            return
        action = topic[len("pulsegrid/cmd/"):]
        raw = (msg.payload or b"").decode("utf-8", "replace").strip()
        try:
            value = json.loads(raw)
            if isinstance(value, dict):
                raw = value.get("value", raw)
        except Exception:
            pass
        LOG.info("comandă %s = %s", action, raw)
        try:
            self.handle_command(action, raw)
        except Exception as exc:
            LOG.error("eroare la comanda %s: %s", action, exc)
            self.publish(f"pulsegrid/result/{action}/state", f"error: {exc}")

    def handle_command(self, action: str, raw: Any):
        if action.startswith("feyree/"):
            sub = action.split("/", 1)[1]
            if sub == "switch":
                self.feyree.set_switch(str(raw).lower() in ("1", "true", "on", "pornește", "start"))
            elif sub == "current":
                amps = int(float(raw))
                self.feyree.set_current(amps)
                self.publish("pulsegrid/ev/setpoint/state", amps)
            elif sub == "mode":
                self.feyree.set_mode(str(raw))
                self.state["control"]["ev_mode"] = str(raw)
            else:
                raise ValueError(f"subcomandă necunoscută: {sub}")

        elif action.startswith("inverter/"):
            sub = action.split("/", 1)[1]
            if sub == "charge_priority":
                self.inverter.write_holding("charge_priority", int(float(raw)))
                self.publish("pulsegrid/inverter/charge_priority/state", int(float(raw)))
            elif sub == "source_priority":
                self.inverter.write_holding("source_priority", int(float(raw)))
                self.publish("pulsegrid/inverter/source_priority/state", int(float(raw)))
            elif sub == "sec_eps_on_soc":
                self.inverter.write_holding("sec_eps_on_soc", int(round(float(raw) * 100)))
                self.publish("pulsegrid/inverter/sec_eps_on_soc/state", float(raw))
            elif sub == "sec_eps_off_soc":
                self.inverter.write_holding("sec_eps_off_soc", int(round(float(raw) * 100)))
                self.publish("pulsegrid/inverter/sec_eps_off_soc/state", float(raw))
            elif sub == "recovery_soc":
                # "grid:15" / "battery:40"
                kind, _, val = str(raw).partition(":")
                reg = "on_grid_recovery_soc" if kind == "grid" else "off_grid_recovery_soc"
                self.inverter.write_holding(reg, int(float(val)))
                self.publish(f"pulsegrid/inverter/{reg}/state", float(val))
            else:
                raise ValueError(f"subcomandă necunoscută: {sub}")

        elif action.startswith("bms/"):
            sub = action.split("/", 1)[1]
            if sub == "scan":
                # scanare asincronă — rezultatul vine pe pulsegrid/bms/devices/state
                asyncio.create_task(self._bms_scan())
            elif sub == "connect":
                mac = str(raw).strip()
                if not self.jkbms.set_target(mac):
                    raise ValueError("adresă MAC invalidă")
                self.publish("pulsegrid/bms/mac/state", mac)
            else:
                raise ValueError(f"subcomandă necunoscută: {sub}")

        elif action == "grid_force":
            on = str(raw).lower() in ("1", "true", "on")
            self.force_grid = on
            if on:
                open(self.ccfg.force_grid_file, "w").close()
            elif os.path.exists(self.ccfg.force_grid_file):
                os.remove(self.ccfg.force_grid_file)
            self.publish("pulsegrid/control/grid_force/state", on)
        else:
            raise ValueError(f"comandă necunoscută: {action}")

    async def _bms_scan(self, duration: float = 10.0):
        try:
            devices = await self.jkbms.scan(duration)
            LOG.info("scanare BLE: %d dispozitive", len(devices))
        except Exception as exc:
            LOG.error("scanare BLE eșuată: %s", exc)

    # ----------------------------------------------------------- citire
    def read_inverter(self) -> dict:
        try:
            data = self.inverter.read_map(INPUT_REGISTERS, 0x04)
        except NotImplementedError as exc:
            LOG.error("%s", exc)
            return {}
        except Exception as exc:
            LOG.warning("citire invertor eșuată: %s", exc)
            return {}
        if not data:
            return {}
        # --- normalizare la numele canonice folosite peste tot ---
        # (control_logic și publish_state lucrează cu aceste chei)
        canon: dict[str, float] = {}
        for raw_key, value in data.items():
            canon[RAW_TO_CANON.get(raw_key, raw_key)] = value
        data = canon
        # putere baterie: încărcare pozitivă, descărcare negativă
        charge = data.get("battery_charge_power", 0.0)
        discharge = data.get("battery_discharge_power", 0.0)
        data["battery_power"] = round(charge - discharge, 1)
        # putere PV pe șiruri (dacă invertorul nu o raportează separat)
        if "pv1_voltage" in data and "pv1_current" in data and "pv1_power" not in data:
            data["pv1_power"] = round(data["pv1_voltage"] * data["pv1_current"], 1)
        if "pv2_voltage" in data and "pv2_current" in data and "pv2_power" not in data:
            data["pv2_power"] = round(data["pv2_voltage"] * data["pv2_current"], 1)
        return data

    def read_holding_state(self) -> dict:
        try:
            return self.inverter.read_map(HOLDING_REGISTERS, 0x03)
        except NotImplementedError:
            return {}
        except Exception:
            return {}

    def control_logic(self, inv: dict, bms: dict, ev: dict) -> dict:
        """Calculează surplusul și decizia de încărcare."""
        ctl = self.state.setdefault("control", {})
        pv = float(inv.get("pv_power", 0) or 0)
        load = float(inv.get("load_power", 0) or 0)
        ev_power = float(ev.get("power", 0) or 0)

        soc = bms.get("battery_soc")
        if soc is None:
            soc = inv.get("battery_soc")
        soc = float(soc) if soc is not None else None

        house = max(load - ev_power, 0.0)
        surplus = pv - house
        ctl["pv_power"] = round(pv, 1)
        ctl["house_power"] = round(house, 1)
        ctl["surplus"] = round(surplus, 1)
        ctl["battery_soc"] = soc
        ctl["ev_power"] = round(ev_power, 1)

        forced = self.force_grid or os.path.exists(self.ccfg.force_grid_file)
        ctl["grid_force"] = forced

        if forced:
            amps = self.ccfg.grid_force_amps
            ctl["mode"] = "force_grid"
            ctl["target_amps"] = amps
            return ctl

        target = pick_amps(surplus, self.ccfg.safety_margin_w, self.ccfg.min_amps)
        ctl["mode"] = "solar"
        ctl["target_amps"] = target

        if not self.ccfg.auto_control:
            ctl["decision"] = "control automat dezactivat"
            ctl["should_charge"] = False
            return ctl

        soc_ok = False
        if soc is not None:
            if ev.get("charging"):
                soc_ok = soc >= self.ccfg.soc_stop
            else:
                soc_ok = soc >= self.ccfg.soc_start
        else:
            soc_ok = False  # fără SOC nu riscăm să scoatem bateria casei

        if soc_ok and target >= self.ccfg.min_amps:
            ctl["decision"] = f"pornire la {target}A (surplus {surplus:.0f}W, SOC {soc:.0f})"
        elif not soc_ok and soc is not None:
            ctl["decision"] = (
                f"oprire — bateria casei la {soc:.0f}% "
                f"(prag pornire {self.ccfg.soc_start}%)"
            )
            # fără încărcare permisă nu există treaptă țintă
            ctl["target_amps"] = 0
        else:
            ctl["decision"] = (
                f"oprire (surplus {surplus:.0f}W" + (f", SOC {soc:.0f}" if soc is not None else "") + ")"
            )
            ctl["target_amps"] = 0
        ctl["should_charge"] = bool(soc_ok and target >= self.ccfg.min_amps)
        return ctl

    def apply_control(self, ev: dict, ctl: dict):
        """Aplică decizia asupra stației Feyree."""
        if not self.cfg.get("feyree", {}).get("enabled"):
            return
        should = bool(ctl.get("should_charge"))
        target = int(ctl.get("target_amps", 0))
        try:
            if should:
                if ev.get("setpoint") != target:
                    self.feyree.set_current(target)
                    LOG.info("Feyree: curent setat la %dA", target)
                if not ev.get("charging"):
                    self.feyree.set_switch(True)
                    LOG.info("Feyree: încărcare pornită")
            else:
                if ev.get("charging") and ev.get("on"):
                    self.feyree.set_switch(False)
                    LOG.info("Feyree: încărcare oprită (%s)", ctl.get("decision"))
        except Exception as exc:
            LOG.error("aplicare control eșuată: %s", exc)

    # ----------------------------------------------------------- buclă
    async def loop(self):
        ev_interval = float(self.cfg.get("feyree", {}).get("poll_seconds", 10))
        bms_interval = float(self.cfg.get("jkbms", {}).get("poll_seconds", 20))
        inv_interval = float(self.cfg.get("inverter", {}).get("poll_seconds", 5))

        last_ev = 0.0
        last_bms = 0.0
        last_inv = 0.0
        last_pub = 0.0

        self.loop_ref["loop"] = asyncio.get_running_loop()

        # sesiune BLE persistentă pentru JK BMS
        if self.cfg.get("jkbms", {}).get("enabled"):
            self.jkbms.start()
            self.publish("pulsegrid/bms/mac/state", self.jkbms.mac or "")

        while True:
            now = time.time()

            if now - last_inv >= inv_interval:
                last_inv = now
                inv = self.read_inverter()
                if inv:
                    self.state["inverter"] = inv
                hold = self.read_holding_state()
                if hold:
                    for src, dst in (("charge_priority", "charge_priority"),
                                     ("source_priority", "source_priority"),
                                     ("sec_eps_on_soc", "sec_eps_on_soc"),
                                     ("sec_eps_off_soc", "sec_eps_off_soc"),
                                     ("on_grid_recovery_soc", "on_grid_recovery_soc"),
                                     ("off_grid_recovery_soc", "off_grid_recovery_soc")):
                        if src in hold:
                            val = hold[src]
                            if src.startswith("sec_eps"):
                                val = round(val, 2)
                            self.state["inverter"][dst] = val

            if now - last_bms >= bms_interval:
                last_bms = now
                if self.cfg.get("jkbms", {}).get("enabled"):
                    bms = self.jkbms.read()
                    if bms:
                        self.state["bms"] = bms
                        # SOC-ul din BMS are prioritate față de estimarea invertorului
                        self.state["inverter"].update(
                            {k: v for k, v in bms.items() if k in
                             ("battery_soc", "battery_voltage", "battery_current",
                              "battery_temp", "battery_soh", "battery_cycles")}
                        )

            if now - last_ev >= ev_interval:
                last_ev = now
                if self.cfg.get("feyree", {}).get("enabled"):
                    try:
                        ev = self.feyree.read()
                        if ev:
                            self.state["ev"] = ev
                    except Exception as exc:
                        LOG.warning("citire Feyree eșuată: %s", exc)

            if self.cfg.get("jkbms", {}).get("enabled"):
                self.state["bms_meta"] = {
                    "connected": 1 if self.jkbms.connected else 0,
                    "mac": self.jkbms.mac or "",
                    "scanning": 1 if self.jkbms.scanning else 0,
                    "devices": self.jkbms.last_scan,
                }
                self.publish("pulsegrid/bms/connected/state",
                             1 if self.jkbms.connected else 0)
                self.publish("pulsegrid/bms/mac/state", self.jkbms.mac or "")

            ctl = self.control_logic(self.state.get("inverter", {}), self.state.get("bms", {}),
                                     self.state.get("ev", {}))
            self.state["control"] = ctl
            self.apply_control(self.state.get("ev", {}), ctl)

            if now - last_pub >= 2:
                last_pub = now
                try:
                    self.publish_state()
                except Exception as exc:
                    LOG.warning("publicare eșuată: %s", exc)

            await asyncio.sleep(1)

    async def http_server(self):
        if not self.cfg.get("http", {}).get("enabled"):
            return
        import http.server
        import socketserver

        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _json(self, code: int, payload: Any):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/api/state", "/api/state.json"):
                    self._json(200, bridge.state)
                elif self.path == "/health":
                    self._json(200, {"ok": True, "ts": int(time.time())})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0) or 0)
                raw = self.rfile.read(length).decode("utf-8", "replace")
                path = self.path.split("?")[0]
                if path == "/api/ble/scan":
                    # scanare BLE (răspuns imediat, rezultatul vine pe MQTT)
                    asyncio.run_coroutine_threadsafe(
                        bridge._bms_scan(), bridge.loop_ref["loop"])
                    self._json(200, {"ok": True, "scanning": True})
                elif path == "/api/ble/connect":
                    try:
                        mac = raw.strip().strip('"')
                        ok = bridge.jkbms.set_target(mac)
                        self._json(200 if ok else 400,
                                   {"ok": ok, "mac": mac})
                    except Exception as exc:
                        self._json(400, {"ok": False, "error": str(exc)})
                elif path.startswith("/api/cmd/"):
                    action = path[len("/api/cmd/"):]
                    try:
                        bridge.handle_command(action, raw)
                        self._json(200, {"ok": True, "action": action})
                    except Exception as exc:
                        self._json(400, {"ok": False, "error": str(exc)})
                else:
                    self._json(404, {"error": "not found"})

            def log_message(self, fmt, *args):  # silence
                pass

        port = int(self.cfg.get("http", {}).get("port", 8080))
        socketserver.TCPServer.allow_reuse_address = True
        with socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler) as httpd:
            LOG.info("API HTTP pe http://0.0.0.0:%d/api/state", port)
            await asyncio.get_running_loop().run_in_executor(None, httpd.serve_forever)


# ==========================================================================
async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(CFG.get("log_file", "/var/log/pulsegrid_bridge.log"))
            if os.path.isdir(os.path.dirname(CFG.get("log_file", "/var/log")))
            else logging.StreamHandler(),
        ],
    )
    LOG.info("=" * 62)
    LOG.info("PulseGrid Bridge — SANDISOLAR SD-PRO-EU + JK BMS + Feyree")
    LOG.info("Config: %s", CONFIG_PATH)
    LOG.info("=" * 62)

    bridge = Bridge(CFG)
    try:
        bridge.mqtt_connect()
    except Exception as exc:
        LOG.error("conectare MQTT eșuată: %s — reîncerc în buclă", exc)

    async def mqtt_retry():
        while True:
            await asyncio.sleep(15)
            if not bridge.client or not bridge.client.is_connected():
                try:
                    bridge.mqtt_connect()
                except Exception as exc:
                    LOG.warning("reconectare MQTT: %s", exc)

    tasks = [asyncio.create_task(bridge.loop()),
             asyncio.create_task(mqtt_retry()),
             asyncio.create_task(bridge.http_server())]
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
