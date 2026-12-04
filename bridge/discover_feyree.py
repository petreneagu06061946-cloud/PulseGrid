#!/usr/bin/env python3
"""
discover_feyree.py — descoperă layout-ul DP-urilor stației Feyree Type2 32A 7 kW.

De ce: ghidul original (Ghid_Automatizare_MG4_PiZero2W.zip) folosește
DP 1 (switch), DP 4 (curent), DP 9 (putere) — layout-ul AFYEEV, care NU se
aplică stației Feyree. Pentru Feyree (protocol Tuya local) maparea reală este:
    101 stare, 102/105 tensiune/curent, 109 putere (0.1 kW), 112 energie
    sesiune (0.1 kWh), 113 setarea maximă (Max16A/Max32A/...),
    114/115/116/117 = setpoint curent (în funcție de 113), 124 ChargingOperation.

Rulare:
    python3 discover_feyree.py --id <device_id> --key <local_key> --ip <ip>
    python3 discover_feyree.py --id ... --key ... --ip ... --test-current 16

Cerințe: cont gratuit pe iot.tuya.com pentru Device ID + Local Key.
Obținere cu:  python3 -m tinytuya wizard
"""

from __future__ import annotations

import argparse
import json
import sys

import tinytuya

# layout cunoscut pentru familia Feyree / Kolanky / Absina
FEYREE_DP = {
    "work_state": 3, "fault": 10, "work_mode": 14, "balance_energy": 15,
    "clear_energy": 16, "switch": 18, "system_version": 23,
    "charge_energy_once": 25, "online_state": 27, "device_state": 101,
    "voltage": 102, "voltage_l2": 103, "voltage_l3": 104,
    "current": 105, "current_l2": 106, "current_l3": 107,
    "phase": 108, "power": 109, "temp": 110, "temp2": 111,
    "session_energy": 112, "max_set": 113, "set_16a": 114, "set_32a": 115,
    "set_40a": 116, "set_50a": 117, "delay_time": 118, "define_time": 119,
    "ctime": 120, "charging_time": 121, "require_rfid": 122, "rfid": 123,
    "operation": 124,
}

CURRENT_DP_BY_MAX = {
    "Max16A": ("set_16a", 6, 16),
    "Max32A": ("set_32a", 6, 32),
    "Max40A": ("set_40a", 8, 40),
    "Max50A": ("set_50a", 8, 50),
}

SCALES = {
    "power": (109, 1000.0, "W (0.1 kW brut)"),
    "session_energy": (112, 0.1, "kWh (0.1 brut)"),
    "charge_energy_once": (25, 0.01, "kWh (0.01 brut)"),
    "balance_energy": (15, 0.001, "kWh (0.001 brut)"),
    "current": (105, 10.0, "A (0.1 brut)"),
    "voltage": (102, 1.0, "V"),
    "temp": (110, 0.1, "°C (0.1 brut)"),
    "charging_time": (121, 0.1, "h (0.1 brut)"),
}


def dump(dev: tinytuya.OutletDevice) -> dict:
    status = dev.status()
    if not isinstance(status, dict) or "dps" not in status:
        raise SystemExit(f"răspuns neașteptat de la stație: {status}")
    return {str(k): v for k, v in status["dps"].items()}


def main() -> int:
    ap = argparse.ArgumentParser(description="Descoperă DP-urile stației Feyree")
    ap.add_argument("--id", required=True, help="Device ID (Tuya)")
    ap.add_argument("--key", required=True, help="Local key")
    ap.add_argument("--ip", required=True, help="IP local al stației")
    ap.add_argument("--version", default="3.4")
    ap.add_argument("--test-current", type=int, default=0,
                    help="Scrie o treaptă de curent (ex. 16) pentru test")
    ap.add_argument("--json", action="store_true", help="Afișează doar JSON")
    args = ap.parse_args()

    dev = tinytuya.OutletDevice(
        dev_id=args.id, address=args.ip, local_key=args.key, version=args.version
    )
    dev.set_socketTimeout(10)

    try:
        dps = dump(dev)
    except Exception as exc:
        print(f"Eroare la citirea stației: {exc}\n"
              f"Verifică: (1) stația e pornită, (2) Local Mode e activat în app, "
              f"(3) IP-ul e corect, (4) protocol version e {args.version}.")
        return 1

    reverse = {v: k for k, v in FEYREE_DP.items()}
    report = {
        "dps_count": len(dps),
        "dps": {k: dps[k] for k in sorted(dps, key=lambda x: int(x))},
        "named": {},
    }

    print(f"\n=== {len(dps)} DP-uri primite ===\n")
    for k in sorted(dps, key=lambda x: int(x)):
        name = reverse.get(int(k), "?")
        extra = ""
        if name in SCALES:
            dp, scale, unit = SCALES[name]
            try:
                extra = f"   → {float(dps[k]) * scale:.2f} {unit}"
            except (TypeError, ValueError):
                pass
        print(f"  DP {k:>3}  {name:<20} = {dps[k]!r}{extra}")
        report["named"][name] = dps[k]

    # --- detecția DP-ului de curent ---
    max_set = str(dps.get("113", ""))
    detected = None
    if max_set in CURRENT_DP_BY_MAX:
        detected = CURRENT_DP_BY_MAX[max_set][0]
    else:
        for name in ("set_32a", "set_16a", "set_40a", "set_50a"):
            if str(FEYREE_DP[name]) in dps:
                detected = name
                break
    if detected is None and "4" in dps:
        detected = "afyeev_4 (DP 4)"

    switch_dp = next((d for d in (124, 18, 112) if str(d) in dps), None)

    print("\n=== Detectare ===")
    print(f"  Setare maximă (DP 113) : {max_set or 'neprecizat'}")
    print(f"  DP setpoint curent     : {detected or 'NEDETECTAT'}")
    print(f"  DP pornire/oprire      : {switch_dp or 'NEDETECTAT'}")
    report["detected"] = {
        "max_set": max_set, "current_dp": detected, "switch_dp": switch_dp,
    }

    if detected and detected.startswith("set_"):
        name, lo, hi = CURRENT_DP_BY_MAX[max_set] if max_set in CURRENT_DP_BY_MAX else (detected, 6, 32)
        report["detected"]["current_range"] = [lo, hi]
        print(f"  Interval curent        : {lo}–{hi} A")

    # --- test opțional de scriere ---
    if args.test_current:
        if not detected:
            print("\nNu s-a detectat DP-ul de curent — test anulat.")
            return 2
        dp = FEYREE_DP[detected] if detected.startswith("set_") else 4
        print(f"\nTest: scriu {args.test_current} A în DP {dp}…")
        try:
            dev.set_value(dp, int(args.test_current))
            after = dump(dev)
            print(f"  OK — DP {dp} = {after.get(str(dp))!r} după scriere")
        except Exception as exc:
            print(f"  Eroare la scriere: {exc}")
            return 3

    print("\n=== Config pentru pulsegrid_bridge.py ===")
    print(json.dumps({
        "feyree": {
            "device_id": args.id,
            "local_key": args.key,
            "ip": args.ip,
            "version": args.version,
        }
    }, indent=2))
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
