"""
Harta de registre Modbus pentru invertorul hibrid SANDISOLAR SD-PRO-EU
(modelul din colet: SD-PRO-48120WP-EU / 48V 12kW, platformă Aohai AO).

Sursa primară: https://github.com/vsajer/sandisolar-ha (MIT, © 2026 Vláďa Šajer)
Documentația de protocol: "Modbus RTU Protocol V2.14" (Aohai) — distribuită în
https://github.com/tigersumy/MQTT-Sandisolar (MIT, © 2026 tigersumy)
Integrare ESPHome de referință: https://github.com/bootuz-dinamon/Sandisolar-Aohai-AO-6KSL-G3-Home-Assistant-integration

Convenții:
  * „Input registers"  = funcția Modbus 0x04 (adresele 0..65535, offset 0-based)
  * „Holding registers" = funcția Modbus 0x03 (adresă 0-based, cf. ESPHome/HA)
  * valori pe 32 biți = 2 registre, cuvântul mare primul (high << 16 | low)
  * scale = factorul de scalare (valoarea brută × scale = valoare fizică)

NOTĂ IMPORTANTĂ: registrii 186 / 178 folosiți în ghidul original
(Ghid_Automatizare_MG4_PiZero2W.zip) sunt registre Solarman V5 generice, NU
valide pentru acest model. La SD-PRO-EU, holding 185 = on_grid_recovery_soc,
holding 187 = off_grid_recovery_soc; citirea lor ca „putere PV / putere sarcină"
produce valori fără sens (de regulă 0).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RegisterDef:
    address: int
    scale: float = 1.0
    count: int = 1
    signed: bool = False
    unit: str = ""
    label: str = ""


# ---------------------------------------------------------------------------
# REGISTRE DE CITIT (INPUT, funcția 0x04)
# ---------------------------------------------------------------------------
INPUT_REGISTERS: dict[str, RegisterDef] = {
    # --- sistem ---
    "inverter_status": RegisterDef(0, label="Stare invertor"),
    "inverter_ac_voltage": RegisterDef(2, 0.1, unit="V", label="Tensiune AC"),
    "inverter_ac_current": RegisterDef(5, 0.1, signed=True, unit="A", label="Curent AC"),
    "inv_temp": RegisterDef(10, 0.1, signed=True, unit="°C", label="Temp. invertor"),
    "boost_temp": RegisterDef(11, 0.1, signed=True, unit="°C", label="Temp. boost"),
    "llc_temp": RegisterDef(12, 0.1, signed=True, unit="°C", label="Temp. LLC"),
    "ambient_temp": RegisterDef(14, 0.1, signed=True, unit="°C", label="Temp. ambiantă"),
    "max_rated_power": RegisterDef(63, unit="W", label="Putere nominală"),

    # --- PV (dual MPPT) ---
    "pv1_voltage": RegisterDef(64, 0.1, unit="V", label="PV1 tensiune"),
    "pv1_current": RegisterDef(65, 0.1, unit="A", label="PV1 curent"),
    "pv2_voltage": RegisterDef(66, 0.1, unit="V", label="PV2 tensiune"),
    "pv2_current": RegisterDef(67, 0.1, unit="A", label="PV2 curent"),
    "pv_power_total": RegisterDef(250, 0.1, count=2, unit="W", label="Putere PV total"),

    # --- rețea ---
    "grid_voltage": RegisterDef(42, 0.1, unit="V", label="Tensiune rețea"),
    "grid_current": RegisterDef(43, 0.1, signed=True, unit="A", label="Curent rețea"),
    "grid_frequency": RegisterDef(51, 0.01, unit="Hz", label="Frecvență rețea"),
    "grid_power_factor": RegisterDef(52, 0.0001, signed=True, unit="", label="Factor de putere"),
    "grid_power": RegisterDef(320, 0.1, count=2, unit="W", label="Putere rețea (import +)"),

    # --- ieșire invertor / sarcină ---
    "inverter_output_apparent_power": RegisterDef(284, 0.1, count=2, unit="VA"),
    "inverter_output_active_power": RegisterDef(286, 0.1, count=2, signed=True, unit="W",
                                                label="Putere activă ieșire (sarcină totală)"),
    "inverter_output_reactive_power": RegisterDef(288, 0.1, count=2, signed=True, unit="var"),

    # --- baterie ---
    "battery_voltage": RegisterDef(127, 0.1, unit="V", label="Tensiune baterie"),
    "battery_soc": RegisterDef(128, unit="%", label="SOC baterie"),
    "battery_status": RegisterDef(130, label="Stare baterie"),
    "battery_current": RegisterDef(141, 0.01, signed=True, unit="A", label="Curent baterie"),
    "battery_temp": RegisterDef(142, 0.1, signed=True, unit="°C", label="Temp. baterie"),
    "bms_max_charge_current": RegisterDef(143, 0.1, unit="A"),
    "bms_max_discharge_current": RegisterDef(144, 0.1, unit="A"),
    "bms_fcc": RegisterDef(145, 0.1, unit="Ah", label="Capacitate plină"),
    "bms_rm": RegisterDef(146, 0.1, unit="Ah", label="Capacitate reală"),
    "bms_cycle_count": RegisterDef(151, label="Nr. cicluri"),
    "bms_soh": RegisterDef(152, unit="%", label="SOH baterie"),
    "battery_charge_power": RegisterDef(351, 0.1, count=2, unit="W", label="Putere încărcare bat."),
    "battery_discharge_power": RegisterDef(349, 0.1, count=2, unit="W", label="Putere descărcare bat."),

    # --- EPS (ieșire secundară / smart load) ---
    "eps_voltage": RegisterDef(55, 0.1, unit="V"),
    "eps_current": RegisterDef(56, 0.1, unit="A"),
    "eps_power": RegisterDef(330, 0.1, count=2, unit="W", label="Putere EPS"),
    "eps_apparent_power": RegisterDef(332, 0.1, count=2, unit="VA"),
    "eps_active_power": RegisterDef(334, 0.1, count=2, unit="W"),
    "eps_energy_today": RegisterDef(407, 0.1, count=2, unit="kWh"),
    "eps_energy_total": RegisterDef(409, 0.1, count=2, unit="kWh"),

    # --- erori / avertismente ---
    "fault_word0": RegisterDef(24), "fault_word1": RegisterDef(25),
    "fault_word2": RegisterDef(26), "fault_word3": RegisterDef(27),
    "fault_word4": RegisterDef(28), "fault_word5": RegisterDef(29),
    "fault_word6": RegisterDef(30), "fault_word7": RegisterDef(31),
    "fault_main_code": RegisterDef(32), "warning_main": RegisterDef(33),
    "fault_sub_code": RegisterDef(34), "warning_sub": RegisterDef(35),
    "bms_error1": RegisterDef(131), "bms_error2": RegisterDef(132),
    "bms_error3": RegisterDef(133), "bms_error4": RegisterDef(134),

    # --- contori de energie ---
    "pv_energy_today": RegisterDef(379, 0.1, count=2, unit="kWh"),
    "pv_energy_total": RegisterDef(381, 0.1, count=2, unit="kWh"),
    "battery_charge_energy_today": RegisterDef(383, 0.1, count=2, unit="kWh"),
    "battery_charge_energy_total": RegisterDef(385, 0.1, count=2, unit="kWh"),
    "battery_discharge_energy_today": RegisterDef(387, 0.1, count=2, unit="kWh"),
    "battery_discharge_energy_total": RegisterDef(389, 0.1, count=2, unit="kWh"),
    "grid_out_energy_today": RegisterDef(411, 0.1, count=2, unit="kWh"),
    "grid_out_energy_total": RegisterDef(413, 0.1, count=2, unit="kWh"),
    "grid_in_energy_today": RegisterDef(415, 0.1, count=2, unit="kWh"),
    "grid_in_energy_total": RegisterDef(417, 0.1, count=2, unit="kWh"),
    "energy_sold_today": RegisterDef(419, 0.1, count=2, unit="kWh"),
    "energy_sold_total": RegisterDef(421, 0.1, count=2, unit="kWh"),
    "energy_bought_today": RegisterDef(423, 0.1, count=2, unit="kWh"),
    "energy_bought_total": RegisterDef(425, 0.1, count=2, unit="kWh"),
    "energy_self_to_load_today": RegisterDef(427, 0.1, count=2, unit="kWh"),
    "energy_self_to_load_total": RegisterDef(429, 0.1, count=2, unit="kWh"),
}


# ---------------------------------------------------------------------------
# REGISTRE DE SCRIERE (HOLDING, funcția 0x03 / 0x06)
# ---------------------------------------------------------------------------
HOLDING_REGISTERS: dict[str, RegisterDef] = {
    "inverter_on_off": RegisterDef(0, label="Pornire/oprire invertor"),
    "device_id": RegisterDef(3),
    "charge_limit": RegisterDef(137, unit="%", label="Limită încărcare"),
    "discharge_limit": RegisterDef(138, unit="%", label="Limită descărcare"),
    "end_of_charge_soc": RegisterDef(139, unit="%", label="SOC final încărcare"),
    "on_grid_discharge_soc": RegisterDef(140, unit="%", label="SOC descărcare pe rețea"),
    "off_grid_discharge_soc": RegisterDef(141, unit="%", label="SOC descărcare off-grid"),
    "gen_charge_enable": RegisterDef(144),
    "ac_charge_enable": RegisterDef(145),
    "charge_priority": RegisterDef(181, label="Prioritate încărcare"),
    "source_priority": RegisterDef(182, label="Prioritate sursă"),
    "on_grid_recovery_soc": RegisterDef(185, unit="%", label="Reconectare la rețea la SOC"),
    "off_grid_recovery_soc": RegisterDef(187, unit="%", label="Revenire pe baterie la SOC"),
    "ac_charge_current_limit": RegisterDef(189, 0.1, unit="A"),
    "lcd_settings_bitmask": RegisterDef(201),
    "beeper_on_off": RegisterDef(207),
    "overload_to_bypass": RegisterDef(208),
    "ac_input_type": RegisterDef(209),

    # --- SecEPS (a doua ieșire AC = "smart load" / priza CEE 32A) ---
    "sec_eps_on_soc": RegisterDef(219, 0.01, unit="%", label="SecEPS pornire la SOC"),
    "sec_eps_on_vbat": RegisterDef(220, 0.1, unit="V", label="SecEPS pornire la tensiune"),
    "sec_eps_off_soc": RegisterDef(221, 0.01, unit="%", label="SecEPS oprire la SOC"),
    "sec_eps_off_vbat": RegisterDef(222, 0.1, unit="V", label="SecEPS oprire la tensiune"),
    "sec_eps_on_pv_power_min": RegisterDef(223, 10, unit="W", label="SecEPS prag putere PV"),

    # --- comunicație ---
    "bluetooth_enable": RegisterDef(231, label="Bluetooth activ"),
}

# ---------------------------------------------------------------------------
# Codificări validate (vezi select.py din integrarea HA)
# ---------------------------------------------------------------------------
SOURCE_PRIORITY_OPTIONS = {
    0: "SOL – Solar First",
    1: "UTI – Grid First",
    2: "SBU – Solar → Battery → Grid",
    10: "OSO – On-Grid Solar Output",
}

CHARGE_PRIORITY_OPTIONS = {
    0: "CSO – Doar Solar",
    1: "SNU – Solar → Rețea",
    2: "OSO – Rețea → Solar",
}

GEN_PORT_WORK_MODE_OPTIONS = {
    0: "Default", 1: "Generator Enable", 2: "Generator Force",
    3: "SmartLoad Output", 4: "On Grid Always On",
    5: "Off Grid Immediately Off", 6: "AC Couple on SecEPS Side",
}

# ---------------------------------------------------------------------------
# Traducere registri → chei MQTT publicate de bridge
# ---------------------------------------------------------------------------
# Cheile sunt aceleași pe care le așteaptă PulseGrid v34.
INPUT_TO_TOPIC = {
    "pv_power_total": "pv_power",
    "pv1_voltage": "pv1_voltage",
    "pv1_current": "pv1_current",
    "pv2_voltage": "pv2_voltage",
    "pv2_current": "pv2_current",
    "battery_voltage": "battery_voltage",
    "battery_soc": "battery_soc",
    "battery_current": "battery_current",
    "battery_temp": "battery_temp",
    "battery_charge_power": "battery_power",
    "battery_discharge_power": "battery_discharge_power",
    "bms_soh": "battery_soh",
    "bms_cycle_count": "battery_cycles",
    "grid_voltage": "grid_voltage",
    "grid_current": "grid_current",
    "grid_frequency": "grid_frequency",
    "grid_power": "grid_power",
    "inverter_output_active_power": "load_power",
    "inverter_ac_voltage": "inverter_ac_voltage",
    "inverter_ac_current": "inverter_ac_current",
    "inv_temp": "temperature",
    "ambient_temp": "ambient_temperature",
    "eps_power": "eps_power",
    "eps_voltage": "eps_voltage",
    "eps_current": "eps_current",
    "inverter_status": "inverter_status",
    "fault_main_code": "fault_code",
    "warning_main": "warning_code",
    "pv_energy_today": "pv_energy_today",
    "pv_energy_total": "pv_energy_total",
    "grid_in_energy_today": "grid_import_today",
    "grid_out_energy_today": "grid_export_today",
    "battery_charge_energy_today": "battery_charge_today",
    "battery_discharge_energy_today": "battery_discharge_today",
}


def decode(registers, scale: float = 1.0, signed: bool = False) -> float:
    """Decode unul sau două registre Modbus în valoare fizică.

    Pentru 2 registre: cuvântul mare primul (high << 16 | low).
    """
    if not registers:
        return 0.0
    if len(registers) == 1:
        value = registers[0]
        if signed and value > 32767:
            value -= 65536
        return value * scale
    if len(registers) == 2:
        high, low = registers[0], registers[1]
        value = (high << 16) | low
        if signed and value > 0x7FFFFFFF:
            value -= 0x100000000
        return value * scale
    value = 0
    for i, reg in enumerate(registers):
        value |= reg << (16 * i)
    if signed and value > 0x7FFFFFFF:
        value -= 0x100000000
    return value * scale


def groups_for_read() -> list[tuple[int, int, int]]:
    """Construiește lista (start, count, function_code) pentru citiri eficiente.

    Funcția 0x04 = input registers, 0x03 = holding registers.
    Se grupează registrele consecutive în blocuri de maximum 100.
    """
    groups: list[tuple[int, int, int]] = []

    def _blocks(defs: dict[str, RegisterDef], fc: int):
        items = sorted(((d.address, d.count) for d in defs.values()))
        if not items:
            return
        start = items[0][0]
        end = items[0][0] + items[0][1] - 1
        for addr, count in items[1:]:
            new_end = addr + count - 1
            if new_end - start + 1 <= 100 and new_end > end:
                end = new_end
            else:
                groups.append((start, end - start + 1, fc))
                start = addr
                end = new_end
        groups.append((start, end - start + 1, fc))

    _blocks(INPUT_REGISTERS, 0x04)
    _blocks(HOLDING_REGISTERS, 0x03)
    return groups


# ------------------------------------------------------------------ stări
INVERTER_STATUS = {
    0: "Standby", 1: "Funcționare", 2: "Suspension", 3: "Fault",
    4: "Încărcare lentă", 5: "Descărcare lentă", 6: "Autotest",
}

BATTERY_STATUS = {
    0: "Neconectată", 1: "Oprită", 2: "Oprire (lent)", 3: "Standby",
    4: "Încărcare (pulse)", 5: "Descărcare (pulse)", 6: "Încărcare",
    7: "Descărcare", 8: "Descărcare în așteptare", 9: "Încărcare în așteptare",
    10: "Descărcare în așteptare", 11: "Suspendare încărcare",
    12: "Suspendare descărcare", 13: "Bypass",
}
