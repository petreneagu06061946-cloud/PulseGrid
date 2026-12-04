#!/usr/bin/env python3
"""
probe_jkbms.py — verifică comunicarea Bluetooth LE cu JK BMS-ul.

Rulare (pe Pi Zero 2W):
    ./venv/bin/python probe_jkbms.py --mac AA:BB:CC:DD:EE:FF
    ./venv/bin/python probe_jkbms.py --mac AA:BB:CC:DD:EE:FF --scan

Ce face:
  * (opțional) scanează BLE ca să găsească adresa BMS-ului;
  * se conectează, cere frame-ul „cell info" (0x96);
  * validează CRC-ul frame-ului și afișează valorile decodate
    (SOC, tensiune, curent, temperatură, cicluri, SOH, capacitate).

Protocol: JK02 BLE — frame-uri de 300 de octeți, CRC-8 = suma octeților 0..298.
Referință: https://github.com/syssi/esphome-jk-bms
"""

from __future__ import annotations

import argparse
import asyncio
import sys

try:
    from bleak import BleakClient, BleakScanner
except ImportError:
    print("Lipsește bleak: ./venv/bin/pip install bleak")
    sys.exit(1)

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from pulsegrid_bridge import (  # noqa: E402
    JK_CMD_CELL_INFO,
    JK_FRAME_SIZE,
    JK_FRAME_TYPE_CELL_INFO,
    _crc8,
    jk_decode_cell_info,
)


async def scan() -> None:
    print("Scanez BLE 15 s…")
    devices = await BleakScanner.discover(timeout=15.0)
    if not devices:
        print("Niciun dispozitiv BLE găsit.")
        return
    print(f"\n{'MAC':<20} {'RSSI':>6}  Nume")
    for d in devices:
        rssi = getattr(d, "rssi", None)
        print(f"{d.address:<20} {str(rssi):>6}  {d.name}")


async def probe(mac: str, char_uuid: str, timeout: float) -> int:
    buf = bytearray()
    frames = 0
    errors = 0

    def on_notify(sender, data):
        nonlocal frames, errors
        buf.extend(data)
        while len(buf) >= 4:
            if buf[:4] != b"\x55\xaa\xeb\x90":
                del buf[0]
                continue
            if len(buf) < JK_FRAME_SIZE:
                return
            frame = bytes(buf[:JK_FRAME_SIZE])
            del buf[:JK_FRAME_SIZE]
            if frame[4] != JK_FRAME_TYPE_CELL_INFO:
                continue
            crc_ok = _crc8(frame[:299]) == frame[299]
            if not crc_ok:
                errors += 1
                print("  frame cu CRC invalid — ignorat")
                continue
            frames += 1
            dec = jk_decode_cell_info(frame)
            if not dec:
                print("  frame valid, dar valori în afara intervalului plausibil")
                continue
            print(f"\n--- frame #{frames} ---")
            for k, v in dec.items():
                print(f"  {k:<18} {v}")
            if frames >= 3:
                return

    print(f"Conectare la {mac} …")
    async with BleakClient(mac, timeout=20.0) as client:
        await client.start_notify(char_uuid, on_notify)
        await client.write_gatt_char(char_uuid, JK_CMD_CELL_INFO)
        print("Am cerut frame-ul cell info (0x96); aștept 20 s…")
        await asyncio.sleep(timeout)
        await client.stop_notify(char_uuid)

    print(f"\nFrame-uri valide: {frames} · CRC-uri invalide: {errors}")
    if frames:
        print("BLE cu JK BMS funcționează — puntea poate citi SOC-ul.")
        return 0
    print("Nu s-a primit niciun frame valid.")
    print("Verifică: (1) BMS-ul e pornit, (2) distanța Pi↔BMS ≤ 5 m,"
          " (3) caracteristica BLE, (4) nu există alt client conectat (aplicatia mobilă).")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Probă BLE pentru JK BMS")
    ap.add_argument("--mac", default="", help="adresa MAC a BMS-ului")
    ap.add_argument("--char", default="0000ffe1-0000-1000-8000-00805f9b34fb")
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--scan", action="store_true", help="scanează doar dispozitivele BLE")
    args = ap.parse_args()

    if args.scan or not args.mac:
        asyncio.run(scan())
        return 0
    return asyncio.run(probe(args.mac, args.char, args.timeout))


if __name__ == "__main__":
    sys.exit(main())
