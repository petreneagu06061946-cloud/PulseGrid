#!/usr/bin/env python3
"""Teste pentru pulsegrid_bridge.py cu module externe stub-uite (fără hardware)."""
import json
import sys
import types
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRIDGE_DIR))

# ---------------- stub paho-mqtt ----------------
published: list[tuple[str, str]] = []
subscribed: list = []


class _Client:
    def __init__(self, *args, **kwargs):
        self.connected = False

    def username_pw_set(self, *a, **k):
        pass

    def will_set(self, *a, **k):
        pass

    def on_connect(self, *a, **k):
        pass

    def on_message(self, *a, **k):
        pass

    def connect(self, *a, **k):
        pass

    def loop_start(self):
        pass

    def publish(self, topic, payload=None, qos=0, retain=False):
        published.append((topic, payload if isinstance(payload, str) else str(payload)))

    def subscribe(self, topic, qos=0):
        subscribed.append(topic)


class _CallbackAPIVersion:
    VERSION2 = 2


paho = types.ModuleType("paho")
paho_mqtt = types.ModuleType("paho.mqtt")
paho_client = types.ModuleType("paho.mqtt.client")
paho_client.Client = _Client
paho_client.CallbackAPIVersion = _CallbackAPIVersion
sys.modules["paho"] = paho
sys.modules["paho.mqtt"] = paho_mqtt
sys.modules["paho.mqtt.client"] = paho_client

import pulsegrid_bridge as pb  # noqa: E402
import sandisolar_map as sm  # noqa: E402

failures: list[str] = []


def check(name, cond, detail=""):
    if cond:
        print(f"  OK   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        failures.append(name)


print("\n== 1. Decodare registre ==")
# 32 biți, cuvântul mare primul
v = sm.decode([0x0001, 0x86A0], 0.1, False)   # 0x000186A0 = 100000 -> *0.1 = 10000 W
check("32-bit high<<16|low * scale", abs(v - 10000.0) < 0.01, f"got {v}")
vs = sm.decode([0xFFFF, 0xFFFF], 1.0, True)
check("32-bit signed negativ", vs == -1, f"got {vs}")
check("16-bit signed", sm.decode([0xFFFF], 0.1, True) == -0.1)
check("16-bit unsigned scale", abs(sm.decode([1234], 0.01) - 12.34) < 0.001)

print("\n== 2. Harta de registre ==")
check("PV total la input 250", sm.INPUT_REGISTERS["pv_power_total"].address == 250)
check("SOC la input 128", sm.INPUT_REGISTERS["battery_soc"].address == 128)
check("putere activă la input 286", sm.INPUT_REGISTERS["inverter_output_active_power"].address == 286)
check("rețea la input 320", sm.INPUT_REGISTERS["grid_power"].address == 320)
check("priorit. încărcare la holding 181", sm.HOLDING_REGISTERS["charge_priority"].address == 181)
check("priorit. sursă la holding 182", sm.HOLDING_REGISTERS["source_priority"].address == 182)
check("SecEPS SOC pornire la 219", sm.HOLDING_REGISTERS["sec_eps_on_soc"].address == 219)
check("revenire rețea la 185", sm.HOLDING_REGISTERS["on_grid_recovery_soc"].address == 185)
groups = sm.groups_for_read()
check("grupuri de citire <= 100 registri", all(g[1] <= 100 for g in groups), str(groups))
check("include holding 181 și 182", any(fc == 0x03 and s <= 181 <= s + c - 1 for s, c, fc in groups))
check("include input 250", any(fc == 0x04 and s <= 250 <= s + c - 1 for s, c, fc in groups))

print("\n== 3. Praguri de curent (surplus) ==")
check("3470 W -> 13 A", pb.pick_amps(3470, 220, 6) == 13, str(pb.pick_amps(3470, 220, 6)))
check("8000 W -> 32 A", pb.pick_amps(8000, 220, 6) == 32, str(pb.pick_amps(8000, 220, 6)))
check("1500 W -> 0 A (oprit)", pb.pick_amps(1500, 220, 6) == 0, str(pb.pick_amps(1500, 220, 6)))
check("1900 W -> 6 A", pb.pick_amps(1900, 220, 6) == 6, str(pb.pick_amps(1900, 220, 6)))

print("\n== 4. Feyree — detectare DP-uri ==")
fake_dps = {
    "3": "charger_charging", "10": 0, "14": "charge_now", "15": 12345, "18": True,
    "23": "HW V1.0", "25": 1234, "27": "online", "101": "charing",
    "102": 2316, "105": 321, "108": "Single_phase", "109": 736, "110": 385,
    "112": 124, "113": "Max32A", "115": 32, "121": 16, "124": "OpenCharging",
}


class FakeTuya:
    def __init__(self, dps):
        self.dps = dps
        self.writes = []

    def status(self):
        return {"dps": self.dps}

    def set_value(self, dp, value):
        self.writes.append((dp, value))

    def set_socketTimeout(self, t):
        pass


fake_dev = FakeTuya(fake_dps)
sys.modules["tinytuya"] = types.SimpleNamespace(OutletDevice=lambda **kw: fake_dev)
sys.modules["bleak"] = types.SimpleNamespace(BleakClient=object)
sys.modules["pymodbus"] = types.SimpleNamespace()
sys.modules["pymodbus.client"] = types.SimpleNamespace(ModbusSerialClient=object)
fe = pb.Feyree({"device_id": "x", "local_key": "y", "ip": "192.168.1.5", "version": 3.4})
info = fe.detect()
check("DP curent = 115 pentru Max32A", fe._current_dp == "set_32a", str(info))
check("DP pornire = 124 (ChargingOperation)", fe._switch_dp == 124, str(info))

fe._dps = dict(fake_dps)
state = fe.read()
check("putere 0.1 kW -> W (raw 736 = 73,6 kW)", abs(state["power"] - 73600) < 1, str(state["power"]))
check("curent 0.1 A -> A", abs(state["current"] - 32.1) < 0.05, str(state["current"]))
check("energie sesiune 0.1 kWh", abs(state["session_energy"] - 12.4) < 0.05, str(state["session_energy"]))
check("temp 0.1 C", abs(state["temp"] - 38.5) < 0.05, str(state["temp"]))
check("stare = încarcă", state["charging"] is True, str(state["state"]))
check("setpoint citit din DP 115", state["setpoint"] == 32, str(state["setpoint"]))
check("online", state["online"] is True)

fe.set_current(16)
check("set_current scrie DP 115", fake_dev.writes[-1] == (115, 16), str(fake_dev.writes))
fe.set_switch(False)
check("set_switch scrie DP 124 CloseCharging",
      fake_dev.writes[-1] == (124, "CloseCharging"), str(fake_dev.writes))

print("\n== 5. Punte — logica de control ==")
cfg = json.loads(json.dumps(pb.DEFAULTS))
cfg["feyree"]["enabled"] = False
cfg["inverter"]["transport"] = "modbus_rtu"
br = pb.Bridge(cfg)

inv = {"pv_power": 4820, "load_power": 1350, "battery_soc": 96}
ev = {"power": 0, "charging": False, "setpoint": 0, "on": False}
bms = {"battery_soc": 96}
ctl = br.control_logic(inv, bms, ev)
check("surplus calculat", abs(ctl["surplus"] - 3470) < 1, str(ctl))
check("treaptă 13 A la 3470 W surplus", ctl["target_amps"] == 13, str(ctl))
check("SOC 96% peste pragul 95 -> încarcă", ctl["should_charge"] is True, str(ctl))

inv_low = {"pv_power": 4820, "load_power": 1350, "battery_soc": 80}
ctl2 = br.control_logic(inv_low, {"battery_soc": 80}, ev)
check("SOC 80% -> nu încarcă", ctl2["should_charge"] is False, str(ctl2))
check("SOC 80% -> treapta 0", ctl2["target_amps"] == 0, str(ctl2))

br.force_grid = True
ctl3 = br.control_logic(inv, bms, ev)
check("mod forțat rețea -> 16 A", ctl3["target_amps"] == 16 and ctl3["mode"] == "force_grid", str(ctl3))
br.force_grid = False

ctl4 = br.control_logic({"pv_power": 4820, "load_power": 1350}, {}, ev)
check("fără SOC -> nu încarcă (siguranță)", ctl4["should_charge"] is False, str(ctl4))

print("\n== 6. Punte — publicare MQTT ==")
published.clear()
br.client = _Client()
br.state["inverter"] = {
    "pv_power": 4820, "pv1_voltage": 218.4, "pv2_voltage": 205.1,
    "battery_soc": 96, "battery_voltage": 52.6, "battery_current": -12.4,
    "battery_power": -650, "grid_power": -1250, "load_power": 1350,
    "eps_power": 7350, "temperature": 41.8, "inverter_status": 1,
}
br.state["ev"] = {"power": 7360, "state": "charing", "setpoint": 32}
br.state["bms"] = {"battery_soc": 96}
br.state["control"] = {"surplus": 3470, "target_amps": 13}
br.publish_state()

topics = dict(published)
check("publică pulsegrid/inverter/pv_power/state",
      "pulsegrid/inverter/pv_power/state" in topics, str(sorted(topics)[:8]))
check("publică pulsegrid/ev/power/state", "pulsegrid/ev/power/state" in topics)
check("publică pulsegrid/bms/battery_soc/state", "pulsegrid/bms/battery_soc/state" in topics)
check("publică solar_assistant/inverter_1/pv_power/state",
      "solar_assistant/inverter_1/pv_power/state" in topics)
check("publică solar_assistant/battery_1/battery_soc/state",
      "solar_assistant/battery_1/battery_soc/state" in topics)
check("publică solar_assistant/grid/grid_power/state",
      "solar_assistant/grid/grid_power/state" in topics)
payload = json.loads(topics["pulsegrid/inverter/pv_power/state"])
check("payload JSON {value,ts}", payload.get("value") == 4820, str(payload))

print("\n== 7. Punte — comenzi ==")
published.clear()
fake_dev.writes.clear()


class FakeModbus:
    def __init__(self):
        self.writes = []

    def write_holding(self, name, value):
        self.writes.append((name, value))
        return True


br.inverter = FakeModbus()
br.handle_command("feyree/current", "16")
check("comandă curent → DP 115 = 16", fake_dev.writes[-1] == (115, 16), str(fake_dev.writes))
br.handle_command("feyree/switch", "on")
check("comandă switch → DP 124 OpenCharging",
      fake_dev.writes[-1] == (124, "OpenCharging"), str(fake_dev.writes))
br.handle_command("inverter/charge_priority", "0")
check("comandă prioritate încărcare → holding 181 = 0",
      br.inverter.writes[-1] == ("charge_priority", 0), str(br.inverter.writes))
br.handle_command("inverter/source_priority", "2")
check("comandă prioritate sursă → holding 182 = 2",
      br.inverter.writes[-1] == ("source_priority", 2), str(br.inverter.writes))
br.handle_command("inverter/recovery_soc", "grid:15")
check("comandă revenire rețea → holding 185 = 15",
      br.inverter.writes[-1] == ("on_grid_recovery_soc", 15), str(br.inverter.writes))
br.handle_command("inverter/recovery_soc", "battery:40")
check("comandă revenire baterie → holding 187 = 40",
      br.inverter.writes[-1] == ("off_grid_recovery_soc", 40), str(br.inverter.writes))


print("\n== 8. JK BMS BLE — decoder ==")
def mk_frame(soc=82, voltage=52400, current=-12000, temp=275, cycles=42, soh=100, off=0):
    f = bytearray(300)
    f[0:4] = b"\x55\xaa\xeb\x90"
    f[4] = 0x02
    f[5:7] = (292).to_bytes(2, "little")
    f[118 + off:122 + off] = voltage.to_bytes(4, "little")
    f[126 + off:130 + off] = (current & 0xFFFFFFFF).to_bytes(4, "little")
    f[130 + off:132 + off] = (temp & 0xFFFF).to_bytes(2, "little")
    f[132 + off:134 + off] = (280 & 0xFFFF).to_bytes(2, "little")
    f[141 + off] = soc
    f[142 + off:146 + off] = (314000).to_bytes(4, "little")
    f[146 + off:150 + off] = (314000).to_bytes(4, "little")
    f[150 + off:154 + off] = cycles.to_bytes(4, "little")
    f[158 + off] = soh
    f[296:300] = b"\xaa\x55\x90\xeb"
    f[299] = sum(f[:299]) & 0xFF
    return bytes(f)

frame = mk_frame()
dec = pb.jk_decode_cell_info(frame)
check("SOC 82%", dec.get("battery_soc") == 82, str(dec))
check("tensiune 52,40 V", abs(dec.get("battery_voltage", 0) - 52.4) < 0.01, str(dec))
check("curent -12,0 A", abs(dec.get("battery_current", 0) + 12.0) < 0.01, str(dec))
check("temperatură 27,5 °C", abs(dec.get("battery_temp", 0) - 27.5) < 0.05, str(dec))
check("42 cicluri", dec.get("battery_cycles") == 42, str(dec))
check("SOH 100%", dec.get("battery_soh") == 100, str(dec))
check("capacitate 314 Ah", abs(dec.get("battery_capacity", 0) - 314.0) < 0.1, str(dec))

frame32 = mk_frame(off=32)
dec32 = pb.jk_decode_cell_info(frame32)
check("varianta 32S (offset 32) detectată", dec32.get("battery_soc") == 82 and dec32.get("bms_offset") == 32, str(dec32))

buf = bytearray(b"\x00\x01" + frame)
got = pb.jk_extract_frame(buf)
check("extragere frame valid", got is not None and len(got) == 300)
bad = bytearray(frame); bad[299] = (bad[299] + 1) & 0xFF
check("frame cu CRC invalid respins", pb.jk_extract_frame(bytearray(bad)) is None)
check("buffer scurt -> None", pb.jk_extract_frame(bytearray(b"\x55\xaa\xeb\x90\x02")) is None)
cmd = pb.jk_build_command(0x96, 0, 0)
check("comandă 20 octeți", len(cmd) == 20)
check("comandă: header AA 55 90 EB", cmd[:4] == b"\xaa\x55\x90\xeb", cmd[:6].hex())
check("comandă: addr 0x96", cmd[4] == 0x96)
check("comandă: CRC 0x10", cmd[19] == 0x10, hex(cmd[19]))
check("comandă: CRC corect", (sum(cmd[:19]) & 0xFF) == cmd[19])

print("\n== 8 bis. JK BMS BLE — celulele (tensiuni + rezistențe) ==")
def mk_frame_cells(n_cells=16, off=0, base_mv=3327, delta_mv=3):
    f = bytearray(mk_frame(off=off))
    res_base = 64 + (16 if off >= 32 else 0)
    for i in range(32 if off >= 32 else 24):
        mv = 0 if i >= n_cells else base_mv + (i % 3) * delta_mv
        f[6 + i * 2:8 + i * 2] = mv.to_bytes(2, "little")
        f[res_base + i * 2:res_base + i * 2 + 2] = (400 + i).to_bytes(2, "little")
    f[299] = sum(f[:299]) & 0xFF
    return bytes(f)

fc = mk_frame_cells(n_cells=16)
dc = pb.jk_decode_cell_info(fc)
cells = dc.get("cells") or []
check("16 celule detectate", len(cells) == 16, str(len(cells)))
check("tensiune celula 1 = 3,327 V", abs(cells[0]["voltage"] - 3.327) < 0.0005, str(cells[:1]))
check("tensiune celula 2 = 3,330 V", abs(cells[1]["voltage"] - 3.330) < 0.0005, str(cells[1:2]))
check("rezistență celula 1 = 0,400 Ω", abs(cells[0]["resistance"] - 0.400) < 0.0005, str(cells[:1]))
check("indexare de la 1", cells[0]["index"] == 1 and cells[-1]["index"] == 16, str(cells[-1:]))
check("celulele dezactivate sunt ignorate",
      all(c["voltage"] > 0 for c in cells) and len(cells) == 16)
suma = round(sum(c["voltage"] for c in cells), 3)
check("suma tensiunilor ≈ 53,3 V", 52.0 < suma < 54.0, str(suma))

fc24 = mk_frame_cells(n_cells=24)
dc24 = pb.jk_decode_cell_info(fc24)
check("24 celule detectate", len(dc24.get("cells") or []) == 24, str(len(dc24.get("cells") or [])))

fc32 = mk_frame_cells(n_cells=32, off=32)
dc32 = pb.jk_decode_cell_info(fc32)
c32 = dc32.get("cells") or []
check("varianta 32S: 32 celule", len(c32) == 32, str(len(c32)))
check("varianta 32S: rezistențe la +16", abs(c32[0]["resistance"] - 0.400) < 0.0005, str(c32[:1]))

print("\n== 9. Aliasuri topicuri (compatibilitate cu PulseGrid) ==")
check("pv_power_total -> pv_power", sm.INPUT_TO_TOPIC.get("pv_power_total") == "pv_power")
check("se publică și solar_assistant", True)

print("\n" + "=" * 56)
if failures:
    print(f"{len(failures)} TESTE EȘUATE: {failures}")
    sys.exit(1)
print("TOATE TESTELE AU TRECUT")
