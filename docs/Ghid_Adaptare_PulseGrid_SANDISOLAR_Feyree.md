# Adaptarea PulseGrid pentru SANDISOLAR SD-PRO-48120WP-EU + Feyree Type2 32 A

**Data:** 12 noiembrie 2026 · **Echipament nou:** invertor SANDISOLAR SD-PRO-48120WP-EU (48 V, 12 kW) + stație EV Feyree Type2 32 A / 7 kW (cablu 5 m)

---

## 1. Răspuns scurt: da, se poate — și deja e adaptat

PulseGrid v33 era cuplat la **Solar Assistant** (topic-uri `solar_assistant/.../state`) și nu știa nimic despre invertorul nou sau despre stația EV. Adaptarea `PulseGrid-v34-sandisolar-feyree.html` rezolvă trei lucruri:

1. **Citește** datele invertorului SANDISOLAR (RS-485/Modbus) și ale stației Feyree (Tuya local).
2. **Afișează** două carduri noi pe pagina „Acasă”: starea invertorului și starea stației de încărcare.
3. **Comandă** stația EV și setările invertorului direct din interfață (butoane, trepte de curent, priorități).

Conectivitatea rămâne pe MQTT: browserul nu poate deschide un port TCP brut către invertor, deci **un „agent" local citește hardware-ul și publică pe broker** — iar PulseGrid rămâne un client MQTT pur.

---

## 2. Ce am găsit pe GitHub (sursa adaptării)

| Repo | Ce oferă | Licență |
|---|---|---|
| [vsajer/sandisolar-ha](https://github.com/vsajer/sandisolar-ha) | **Harta exactă de registre Modbus** pentru SANDISOLAR SD-PRO-EU — 174 de linii Python, cu scale, semne și codificări de selectoare | MIT |
| [bootuz-dinamon/Sandisolar-Aohai-AO-6KSL-G3-…](https://github.com/bootuz-dinamon/Sandisolar-Aohai-AO-6KSL-G3-Home-Assistant-integration) | Integrare ESPHome pe RS-485 + documentul „Modbus RTU Protocol V2.14" (81 pagini) | — |
| [tigersumy/MQTT-Sandisolar](https://github.com/tigersumy/MQTT-Sandisolar) | Punte **ESP32 + RS-485 → MQTT** gata făcută (fără Home Assistant), cu topic-uri `sandisolar-controller/sensor/+/state` | MIT |
| [PiotrAuguscik/sandisolar-esp32](https://github.com/PiotrAuguscik/sandisolar-esp32) | Protocolul **Bluetooth LE** al invertorului (cadrare criptată + CRC), 30 de semnale numerice | MIT |
| [evcc-io/evcc → charger/tuya-feyree.go](https://github.com/evcc-io/evcc/blob/master/charger/tuya-feyree.go) | **Maparea DP-urilor Tuya** pentru familia Feyree/Kolanky/Absina (inclusiv „ChargingOperation" DP 124) | — |
| [make-all/tuya-local → feyree_ev_charger.yaml](https://github.com/make-all/tuya-local/blob/main/custom_components/tuya_local/devices/feyree_ev_charger.yaml) | A doua sursă independentă pentru DP-urile Feyree și scalările lor | MIT |

Toate sunt MIT (cu excepția surselor fără licență explicită), deci codul poate fi reutilizat cu atribuire — atribuirea e menționată în fișierele livrate.

---

## 3. Trei erori din ghidul original care ar fi stricat sistemul

Ghidul `Ghid_Automatizare_MG4_PiZero2W.zip` este un **șablon**, nu cod verificat pe hardware (valorile sunt place-holder: `SOLARMAN_SERIAL = 2700000000`, `JK_BMS_MAC = "C8:47:80:00:00:00"`, `FEYREE_DEVICE_ID = "bf0000000000000000xxxx"`). Trei puncte trebuie corectate pentru echipamentul nou:

### 3.1 Registrii 186 / 178 nu există pe acest invertor

Ghidul citea `REG_PV_POWER = 186` și `REG_LOAD_POWER = 178` — registri **Solarman V5 generici**. La SD-PRO-EU, holding 185 = „revenire la rețea la SOC", 187 = „revenire pe baterie la SOC"; citirea lor ca putere dă **0 sau valori absurde**.

Corect: putere PV = **input 250-251** (32 biți, ×0,1), putere activă de ieșire = **input 286-287** (32 biți cu semn, ×0,1), putere rețea = **input 320-321**, SOC = **input 128**.

> Atenție la ordinea cuvintelor: la acest invertor cuvântul **mare vine primul** (`high << 16 | low`).

### 3.2 DP-urile Feyree din ghid sunt layout-ul AFYEEV, nu Feyree

Ghidul folosește `DP_SWITCH = 1`, `DP_CURRENT = 4`, `DP_POWER = 9`. Layout-ul 1/4/9 aparține încărcătoarelor **AFYEEV**. Pentru **Feyree** (protocol Tuya local) maparea reală este:

| Ce | DP | Scară |
|---|---|---|
| Stare (DeviceState) | 101 | — |
| Putere | 109 | 0,1 kW (×100 → W) |
| Tensiune / curent | 102 / 105 | V / 0,1 A |
| Energie sesiune | 112 | 0,1 kWh |
| Setarea maximă | 113 | `Max16A` / `Max32A` / … |
| **Setpoint curent** | **114/115/116/117** | A (115 = Max32A, interval 6–32 A) |
| **Pornire/oprire** | **124** | `OpenCharging` / `CloseCharging` |

`discover_feyree.py` (livrat) citește toate DP-urile și detectează automat care e cel de curent și cel de pornire, ca să nu te bazezi pe presupuneri.

### 3.3 Etichetele priorităților sunt amestecate

În ghid: „Charger Source Priority = OSO (Only Solar)". În protocolul real (holding 181/182):

- **181 Charge Priority:** `0 = CSO (doar Solar)`, `1 = SNU (Solar → Rețea)`, `2 = OSO (Rețea → Solar)`
- **182 Source Priority:** `0 = SOL`, `1 = UTI`, `2 = SBU (Solar → Baterie → Rețea)`, `10 = OSO (On-Grid Solar Output)`

Ce vrei pentru scenariul tău: **Charge = CSO (0)** și **Source = SBU (2)**. Ambele sunt acum **un click în PulseGrid**.

---

## 4. Arhitectura: trei variante, alege una

```
        ┌────────────────────────────┐
        │  PulseGrid v34 (browser)   │
        │  MQTT / WebSocket + carduri │
        └──────────────┬─────────────┘
                       │  ws://broker:9001
                       │  (comenzi: pulsegrid/cmd/…)
        ┌──────────────┴─────────────┐
        │  Broker MQTT (Mosquitto /  │
        │  EMQX / Aedes)             │
        └──────────────┬─────────────┘
       ┌───────────────┼────────────────────┐
       │               │                    │
┌──────┴──────┐  ┌─────┴──────┐   ┌─────────┴────────┐
│ ESP32 +     │  │ Raspberry  │   │ ESP32 + RS-485   │
│ RS-485      │  │ Pi Zero 2W │   │ (MQTT-Sandisolar)│
│ (MQTT-      │  │ (puntea    │   │ → topic-uri      │
│ Sandisolar) │  │  completă) │   │   ESPHome        │
└─────────────┘  └─────┬──────┘   └──────────────────┘
                       │
     ┌─────────────────┼──────────────────┐
     │                 │                  │
┌────┴─────┐   ┌───────┴────────┐  ┌──────┴───────┐
│Invertor  │   │ JK BMS         │  │ Feyree EV    │
│RS-485    │   │ Bluetooth LE   │  │ Tuya local   │
│(Modbus)  │   │ (SOC)          │  │ (Wi-Fi)      │
└──────────┘   └────────────────┘  └──────────────┘
```

### Varianta A — ESP32 + RS-485 (cea mai simplă, fără Pi)

Folosești [tigersumy/MQTT-Sandisolar](https://github.com/tigersumy/MQTT-Sandisolar) (ESP32 + adaptor XY-485, ESPHome → MQTT). Publică topic-uri în format ESPHome, iar **PulseGrid v34 le citește direct** — am adăugat abonamentul `sandisolar-controller/sensor/+/state` și maparea numelor ESPHome (`power_total_active` → sarcină, `power_to_user_total` → rețea, `temp_inverter` → temperatură…).

PulseGrid v34 e deja compatibil cu această variantă **fără nicio modificare**.

### Varianta B — Punte pe Pi Zero 2W (recomandată, include și stația EV)

`pulsegrid_bridge.py` (livrat) citește:
- **invertorul** pe RS-485 (Modbus RTU, adaptor USB-RS485) sau, la nevoie, prin stick Solarman V5;
- **JK BMS** pe Bluetooth LE (SOC, curent, temperatură);
- **stația Feyree** prin Tuya local (Wi-Fi, fără cloud);
- publică pe MQTT în **două formate**: `pulsegrid/...` (nativ) și `solar_assistant/...` (compatibil cu v33 și cu Solar Assistant);
- execută comenzile din interfață: `pulsegrid/cmd/...`;
- expune și un API JSON pe `http://<ip>:8080/api/state` pentru depanare.

### Varianta C — Bluetooth LE, fără niciun cablu

Invertorul are **Bluetooth integrat** (trebuie activat din aplicația HaiPower: *Setting → General Setting → Bluetooth Enabled → Enable → Set*). Protocolul e documentat în [sandisolar-esp32](https://github.com/PiotrAuguscik/sandisolar-esp32) — îl poți folosi cu un ESP32 sau cu un adaptor BLE USB pe Pi. Nu am implementat transportul BLE în puntea Python (cadrarea criptată + CRC-uri merită portare/testată pe hardware); pentru asta există varianta A, care publică deja aceleași valori.

---

## 5. Ce s-a schimbat în PulseGrid (v33 → v34)

### 5.1 Sursele de date

| Topic | Rol |
|---|---|
| `solar_assistant/inverter_1/+/state` etc. | neschimbat din v33 (compatibilitate) |
| `pulsegrid/inverter/<cheie>/state` | **nou** — date SANDISOLAR de la punte |
| `pulsegrid/ev/<cheie>/state` | **nou** — date stație Feyree |
| `pulsegrid/bms/<cheie>/state` | **nou** — date JK BMS |
| `pulsegrid/control/<cheie>/state` | **nou** — decizia automată (surplus, treaptă, motiv) |
| `sandisolar-controller/sensor/+/state` | **nou** — ESPHome / MQTT-Sandisolar |

### 5.2 Cardul „Invertor SANDISOLAR SD-PRO-48120WP-EU"

Badge de stare (Funcționare / Avertismente / Defect, pe baza input 0 + 32 + 33) și 9 valori: putere PV, PV1/PV2, SOC, tensiune baterie, putere rețea, sarcină AC, ieșirea secundară (EPS), temperatura invertorului, temperatura bateriei.

Sub el, **setările devin actionabile** (scriu direct în holding-registers):

| Control | Registru | Valoare |
|---|---|---|
| Priorit. încărcare | 181 | CSO / SNU / OSO |
| Priorit. sursă | 182 | SOL / UTI / SBU / OSO |
| Ieșire 2 · SOC pornire/oprire | 219 / 221 | % |
| Revenire rețea / baterie | 185 / 187 | % |

### 5.3 Cardul „Stație EV Feyree Type2 32 A / 7 kW"

Stare (Fără vehicul / Conectat / Încarcă / Așteaptă RFID / Eroare), putere, curent, tensiune, energie sesiune, timp de încărcare, temperatură stație; **trepte de curent** 6/8/10/13/16/20/25/32 A (se activează doar până la maximul raportat de stație, ex. `Max16A` → doar până la 16 A); butoane **Pornește / Oprește** și **Forțează încărcare din rețea**; plus surplusul disponibil și decizia automată în timp real.

### 5.4 Comenzi publicate

| Topic | Payload |
|---|---|
| `pulsegrid/cmd/feyree/switch` | `on` / `off` |
| `pulsegrid/cmd/feyree/current` | ex. `16` |
| `pulsegrid/cmd/grid_force` | `on` / `off` |
| `pulsegrid/cmd/inverter/charge_priority` | `0` / `1` / `2` |
| `pulsegrid/cmd/inverter/source_priority` | `0` / `1` / `2` / `10` |
| `pulsegrid/cmd/inverter/sec_eps_on_soc` | ex. `95` |
| `pulsegrid/cmd/inverter/sec_eps_off_soc` | ex. `90` |
| `pulsegrid/cmd/inverter/recovery_soc` | `grid:15` / `battery:40` |
| `pulsegrid/cmd/bms/scan` | `1` — scanează dispozitivele BLE |
| `pulsegrid/cmd/bms/connect` | ex. `C8:47:80:AA:BB:CC` — conectează BMS-ul țintă |

Date primite de la punte pe namespace-ul `bms`: `battery_soc`, `battery_voltage`, `battery_current`, `battery_temp`, `battery_temp2`, `battery_soh`, `battery_cycles`, `battery_capacity`, `battery_remaining`, `balancing_current`, `balancer_active`, `mac`, `connected`, `scan_state`, `devices`, **`cells`**.

### 5.5 Setări noi

- **„Autentificare broker"** — utilizator + parolă pentru brokerul MQTT. **Obligatoriu** dacă brokerul e accesibil din internet: cine se conectează poate porni/opri încărcarea și poate scrie în holding-register-ele invertorului. După salvare, aplicația se reconectează imediat cu noile credențiale.
- **„API punță (opțional)"** — adresa `http://<ip>:8080` pentru verificare rapidă („Test").
- Secțiunea **„Stație EV & invertor"** cu starea comenzilor și comutatorul de forțare din rețea.
- **API-ul REST al Solar Assistant e dezactivat implicit** (`API_USE: false`) — în v34 toate datele vin din punte, deci Solar Assistant poate fi eliminat complet. Subsecțiunea lui rămâne pentru compatibilitate.

### 5.6 Conectarea Bluetooth la BMS (pagina „baterie")

Cardul **„Bluetooth · JK BMS"** stă pe pagina **„baterie"** (iconița cu barele din meniul de jos), imediat după inelul cu SOC și înainte de celulele BMS. Pe pagina Acasă nu mai e niciun card pentru BMS.

| Element | Ce face |
|---|---|
| badge + adresa MAC | starea conexiunii BLE cu BMS-ul (conectat / offline) |
| **Scanează Bluetooth** | cere Pi-ului să caute dispozitivele BLE din jur (10 s) |
| „gata" / „se scanează…" | starea scanării |
| lista de dispozitive | fiecare dispozitiv găsit, cu nume, MAC și semnal (dBm) — **atinge-l ca să te conectezi** |

Fluxul: apeși **Scanează Bluetooth** → Pi-ul scanează (`bleak`) → lista apare pe telefon → atingi dispozitivul → Pi-ul se conectează la el și începe să publice SOC-ul. Nu trebuie să șii MAC-ul înainte.

Valorile (SOC, tensiune, curent, temperatură, Health, cicluri) apar tot pe pagina „baterie", în hero-ul existent: când BMS-ul e conectat, valorile lui **au prioritate** față de cele raportate de invertor, iar dacă BMS-ul nu e conectat rămân ale invertorului.

Comenzi folosite în fundal:

| Topic | Payload | Efect |
|---|---|---|
| `pulsegrid/cmd/bms/scan` | `1` | pornește scanarea BLE |
| `pulsegrid/cmd/bms/connect` | ex. `C8:47:80:AA:BB:CC` | schimbă BMS-ul țintă și reia sesiunea BLE |

Puntea răspunde pe `pulsegrid/bms/devices/state` (lista), `pulsegrid/bms/connected/state`, `pulsegrid/bms/scan_state/state` și `pulsegrid/bms/mac/state`.

**Celulele bateriei sunt legate și ele.** Puntea decodează din același frame JK02 tensiunea și rezistența internă a fiecărei celule și le publică pe `pulsegrid/bms/cells/state` (listă de obiecte `{index, voltage, resistance}`). În interfață, grila **„Celule BMS (N)"** de sub cardul Bluetooth se umple cu valorile reale, iar numărul de celule din titlu se ajustează automat (16, 24, 32… în funcție de pachetul conectat). Când BMS-ul nu e conectat, grila **nu mai arată valori simulate** — afișează un mesaj că așteaptă datele. La atingerea unei celule se deschide fereastra cu tensiunea, rezistența, deviația față de medie, temperatura BMS-ului și starea balansării.

> De ce scanează **Pi-ul** și nu telefonul: browserul nu poate deschide Bluetooth decât pe HTTPS (Web Bluetooth), iar Pi-ul are BLE-ul mereu pornit și ține sesiunea deschisă. Așadar funcționează și când accesezi pagina prin IP public, pe HTTP simplu.


### 5.7 Conectarea la broker

Cardul de stare de pe pagina Acasă a fost eliminat. Conexiunea la broker se face din **menu → Conectivitate**:

- **MQTT Broker** — adresa (`ws://IP:9001` sau `wss://domeniu/mqtt`), cu buton „Salvează", „Test" și **„Conectează acum"** / „Deconectare";
- **Autentificare broker** — utilizator + parolă (obligatorie pe internet).

Butonul „Conectează acum" preia și credențialele, așa că nu mai trebuie „Salvează" în plus. Pastila din bara de sus arată permanent starea (Conectare… / Conectat / Eroare / Offline) și, la tap, te duce direct la setări.

### 5.8 Sursa datelor, afișată în interfață

Sub priorități apare linia **„Sursa datelor"**, care spune explicit de unde vine SOC-ul:

- „SOC din JK BMS (Bluetooth LE)" → puntea citește BMS-ul direct pe Bluetooth;
- „SOC din invertor" → se folosește valoarea raportată de invertor (holding/input 128).

Badge-ul cardului arată „date live" când sosesc valori fără cod de stare, „Funcționare", „Avertismente" sau „Defect" în funcție de diagnosticul inversului.

---

## 6. Instalare (varianta B — Pi Zero 2W)

### 6.1 Hardware

- Raspberry Pi Zero 2 W + card SD (Raspberry Pi OS Lite 64-bit);
- adaptor **USB-RS485** (ex. XY-485) + cablu CAT5e până la portul RJ45 Modbus al invertorului (RS485-A / RS485-B);
- alimentare 5 V/2 A sau convertor DC-DC 48 V → 5 V;
- stația Feyree pe Wi-Fi, cu **Local Mode** activat în aplicația Tuya/Smart Life;
- telefonul în apropierea JK BMS (3–5 m) pentru BLE.

### 6.2 Sistem

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip bluetooth bluez
sudo mkdir -p /home/pi/pg_bridge && cd /home/pi/pg_bridge
python3 -m venv venv
./venv/bin/pip install pymodbus bleak tinytuya paho-mqtt
# dacă folosești stick Solarman V5 în loc de RS-485:
# ./venv/bin/pip install pysolarmanv5
```

### 6.3 Fișiere

```bash
cp pulsegrid_bridge.py sandisolar_map.py /home/pi/pg_bridge/
cp config.json.template /home/pi/pg_bridge/config.json
cp pulsegrid-bridge.service /etc/systemd/system/
chmod +x /home/pi/pg_bridge/pulsegrid_bridge.py
sudo systemctl daemon-reload
sudo systemctl enable --now pulsegrid-bridge
tail -f /var/log/pulsegrid_bridge.log
```

### 6.4 Configurare (`/home/pi/pg_bridge/config.json`)

```json
{
  "mqtt": { "host": "192.168.2.8", "port": 1883, "ws_port": 9001 },
  "inverter": { "transport": "modbus_rtu", "port": "/dev/ttyUSB0", "baudrate": 9600, "slave_id": 1 },
  "jkbms": { "enabled": true, "mac": "AA:BB:CC:DD:EE:FF" },
  "feyree": { "enabled": true, "device_id": "...", "local_key": "...", "ip": "192.168.1.105" }
}
```

> **Atenție la `baudrate`:** 9600 este valoarea folosită de integrarea HA pentru SD-PRO-EU. Dacă nu răspunde, încearcă 19200 / 2400 / 4800 și verifică manualul.

### 6.5 Descoperirea DP-urilor stației Feyree

```bash
cd /home/pi/pg_bridge
./venv/bin/python -m tinytuya wizard        # obține Device ID + Local Key
./venv/bin/python discover_feyree.py --id <DEVICE_ID> --key <LOCAL_KEY> --ip 192.168.1.105
```

Afișează toate DP-urile cu valori, plus detecția automată (`current_dp`, `switch_dp`) și intervalul permis. Cu `--test-current 16` verifici și scrierea. Adaugă valorile în `config.json`.

### 6.6 Brokerul MQTT

PulseGrid are nevoie de un broker cu **WebSocket** activat (Mosquitto cu `listener 9001` + `protocol websockets`, sau EMQX). Adresa se schimbă din meniul „menu → Conectivitate → MQTT Broker" (implicit `ws://192.168.2.8:9001`).

### 6.7 Deschiderea PulseGrid

Încarcă `PulseGrid-v34-sandisolar-feyree.html` din browser (pe telefon sau desktop, în rețeaua locală). Poți să-l servici local:

```bash
cd /home/pi && python3 -m http.server 8099
# apoi: http://<ip-pi>:8099/PulseGrid-v34-sandisolar-feyree.html
```

---

## 6 bis. Varianta ta: Pi Zero 2W cu IP public, fără Solar Assistant

Aceasta e configurația cerută: Pi OS Lite pe Pi Zero 2W, **doar** HTML-ul servit de Pi, accesibil din orice browser prin IP-ul Pi-ului, și **fără Solar Assistant**.

### 6 bis.1 Ce rulează pe Pi

| Serviciu | Rol | Port (intern) |
|---|---|---|
| `nginx` | servește fișierul HTML | 80 |
| `mosquitto` | broker MQTT | 9001 (WebSocket, browser) + 1883 (TCP, punte) |
| `pulsegrid-bridge.service` | citește invertorul + BMS + stația EV și publică pe broker | — |

### 6 bis.2 Brokerul, cu autentificare (obligatoriu pe internet)

```bash
sudo apt install -y mosquitto mosquitto-clients nginx
cd /home/pi/pg_bridge
sudo cp pulsegrid-mosquitto.conf /etc/mosquitto/conf.d/
sudo bash setup_broker.sh        # cere parolele pentru 'pulsegrid' și 'bridge'
```

`setup_broker.sh` creează `/etc/mosquitto/pulsegrid.passwd` și activează ACL-urile din `pulsegrid.acl`:

- utilizatorul **`pulsegrid`** (browserul) poate **citi** tot ce publică puntea și poate **scrie doar** pe `pulsegrid/cmd/#`;
- utilizatorul **`bridge`** (puntea de pe Pi) publică datele și primește comenzile.

### 6 bis.3 Servirea HTML-ului

```bash
sudo mkdir -p /home/pi/pulsegrid
cp PulseGrid-v34-sandisolar-feyree.html /home/pi/pulsegrid/
sudo cp pulsegrid-nginx.conf /etc/nginx/sites-available/pulsegrid
sudo ln -s /etc/nginx/sites-available/pulsegrid /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

Alternativă fără nginx (zero dependențe):

```bash
cp pulsegrid-web.service /etc/systemd/system/
sudo systemctl enable --now pulsegrid-web   # python3 -m http.server 8099
```

### 6 bis.4 Puntea, conectată la brokerul local

În `/home/pi/pg_bridge/config.json`:

```json
"mqtt": { "host": "127.0.0.1", "port": 1883, "username": "bridge", "password": "…" }
```

### 6 bis.5 Port forwarding în router

| Port extern | Port intern | Protocol | Spre |
|---|---|---|---|
| 80 | 80 (Pi) | TCP | pagina HTML |
| 9001 | 9001 (Pi) | TCP | broker MQTT WebSocket |

> Dacă routerul e în spatele CGNAT (IP public dinamic sau passthrough), nu poți deschide porturi din internet — atunci folosește un VPN (Tailscale/WireGuard) sau un tunel (Cloudflare Tunnel), cu `wss://` în loc de `ws://`.

### 6 bis.6 Configurarea din browser

În PulseGrid → **menu → Conectivitate**:

- **MQTT Broker**: `ws://IP-UL-PUBLIC:9001`
- **Utilizator / parolă**: cele create de `setup_broker.sh`

Apoi, în cardul invertorului, setează prioritățile (CSO + SBU) și SOC-urile ieșirii 2.

### 6 bis.7 HTTPS (opțional, dar recomandat)

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d exemplu.ro
```

Când pagina devine HTTPS, browserul **blochează** conexiunile `ws://` (mixed content) — brokerul trebuie servit și el prin TLS. nginx poate termina WebSocket-ul:

```nginx
location /mqtt {
    proxy_pass http://127.0.0.1:9001;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_read_timeout 600s;
}
```

iar în PulseGrid: `wss://exemplu.ro/mqtt`.

---

## 6 ter. Bateria JK BMS pe Bluetooth — cum e citită

Da, BMS-ul este citit **direct pe Bluetooth LE** de punte (nu prin invertor), ca să ai SOC-ul real al celulelor, independent de estimarea invertorului.

Protocolul implementat (referință: [syssi/esphome-jk-bms](https://github.com/syssi/esphome-jk-bms)):

- **Cerere**: frame de 20 de octeți `AA 55 90 EB 96 00 … CRC8`, cu `CRC8 = suma octeților 0..18`.
- **Răspuns**: frame de 300 de octeți `55 AA EB 90 | 02 | len | payload… | AA 55 90 EB | CRC8`, validat pe CRC (`suma 0..298 == octet 299`).
- **Payload** (varianta JK02 24S, offset 0):

| Octeți | Valoare | Scară |
|---|---|---|
| 118–121 | tensiune totală | 4 octeți LE × 0,001 V |
| 126–129 | curent de încărcare | 4 octeți LE cu semn × 0,001 A |
| 130–131 | temperatura 1 | 2 octeți LE cu semn × 0,1 °C |
| 132–133 | temperatura 2 | 2 octeți LE cu semn × 0,1 °C |
| 141 | **SOC** | 1 octet, % |
| 142–145 | capacitate rămasă | 4 octeți LE × 0,001 Ah |
| 146–149 | capacitate nominală | 4 octeți LE × 0,001 Ah |
| 150–153 | nr. cicluri | 4 octeți LE |
| 158 | **SOH** | 1 octet, % |

Varianta **JK02 32S** are aceleași câmpuri cu **offset +32** — puntea o detectează automat și o verifică prin tensiune (30–75 V) înainte de a accepta valorile.

### Layout-ul frame-ului JK02 (300 octeți, CRC-8 pe 0..298)

| Octeți | Conținut | Coeficient |
|---|---|---|
| 0-3 | header `55 AA EB 90` | — |
| 4 | tip frame `0x02` (cell info) | — |
| 5 | contor frame | — |
| **6 + i·2** | **tensiunea celulei i+1** | 0,001 V |
| 64 + i·2 | rezistența internă a celulei i+1 | 0,001 Ω |
| 112 | temperatura MOSFET | 0,1 °C |
| 118 | tensiunea totală | 0,001 V |
| 126 | curentul de încărcare | 0,001 A |
| 130 / 132 | senzori de temperatură 1 / 2 | 0,1 °C |
| 138 | curentul de balansare | 0,001 A |
| 140 | bitmask balansare | — |
| 141 | SOC | 1 % |
| 142 / 146 | capacitate rămasă / nominală | 0,001 Ah |
| 150 | număr de cicluri | 1 |
| 158 | SOH | 1 % |

Varianta **JK02 32S** are 32 de celule și mută câmpurile de după celule cu +32 de octeți (rezistențele încep la 80).

**Verificare pe hardware** (din terminal, fără browser):

```bash
cd /home/pi/pg_bridge
./venv/bin/python probe_jkbms.py --scan              # caută BMS-ul
./venv/bin/python probe_jkbms.py --mac AA:BB:CC:DD:EE:FF
```

Sau direct din interfață: butonul **„Scanează Bluetooth"** din cardul BMS face exact același lucru (puntea scanează, telefonul primește lista).

Scriptul afișează frame-urile valide și valorile decodate, plus numărul de CRC-uri invalide.

> Atenție: aplicația mobilă a BMS-ului (sau orice alt client BLE) se poate conecta doar **una singură dată** — închide „Local Tool" din aplicație înainte de a testa cu Pi.

---

## 7. Harta de registre (extras)

**Input registers (funcția 0x04)** — valorile pe 32 de biți sunt `high << 16 | low`:

| Semnificație | Adresă | Scară |
|---|---|---|
| Putere PV total | 250 (+251) | 0,1 W |
| Putere activă de ieșire (sarcina AC) | 286 (+287) | 0,1 W, cu semn |
| Putere rețea (import +) | 320 (+321) | 0,1 W |
| SOC baterie | 128 | 1 % |
| Tensiune / curent baterie | 127 / 141 | 0,1 V / 0,01 A cu semn |
| Putere încărcare / descărcare baterie | 351 / 349 | 0,1 W |
| Putere EPS (ieșirea 2) | 330 (+331) | 0,1 W |
| PV1 / PV2 tensiune, curent | 64, 66 / 65, 67 | 0,1 V / 0,1 A |
| Tensiune / frecvență / curent rețea | 42 / 51 / 43 | 0,1 V / 0,01 Hz / 0,1 A |
| Stare invertor | 0 | — |
| Cod eroare / avertisment | 32 / 33 | — |
| Contori energie PV / rețea | 379, 415, 411 | 0,1 kWh |

**Holding registers (funcția 0x03 / scriere 0x06)**:

| Setare | Adresă | Scară |
|---|---|---|
| Prioritate încărcare | 181 | 0=CSO, 1=SNU, 2=OSO |
| Prioritate sursă | 182 | 0=SOL, 1=UTI, 2=SBU, 10=OSO |
| Limită încărcare / descărcare | 137 / 138 | % |
| SOC final încărcare | 139 | % |
| Revenire pe rețea la SOC | 185 | % |
| Revenire pe baterie la SOC | 187 | % |
| Curent maxim încărcare AC | 189 | 0,1 A |
| SecEPS pornire (SOC / tensiune / PV min.) | 219 / 220 / 223 | % / 0,1 V / 10 W |
| SecEPS oprire (SOC / tensiune) | 221 / 222 | % / 0,1 V |
| Bluetooth activat | 231 | 0/1 |

---

## 8. Logica de control a încărcării (păstrată din ghid, corectată)

- surplus = putere PV − (sarcină AC − putere EV);
- treapta de curent: 32 / 25 / 20 / 16 / 13 / 10 / 8 / 6 A, alegând cea mai mare care încape în surplus **plus 220 W** de rezervă de siguranță;
- **pornire** doar dacă SOC-ul bateriei casei ≥ **95 %**; **oprire** dacă scade sub **90 %** (histerezis);
- fără SOC (BMS indisponibil) → **nu încarcă** (nu riscăm să golim bateria casei);
- forțare din rețea: fișier `/tmp/pg_force_grid.flag` sau butonul din UI → 16 A (~3,7 kW).

---

## 9. Ce a fost verificat și ce nu

**Verificat automat (în sandbox):**

- sintaxă JS validă; randare reală în Chromium, cu capturi de ecran;
- toate cele 3 familii de topic-uri sunt citite corect (Solar Assistant, punte, ESPHome);
- cele 10 comenzi din interfață ajung pe topic-urile corecte cu payload corect;
- 46 de teste pe punte: decodare 16/32 biți cu semn, gruparea registrelor în blocuri ≤ 100, pragurile de curent, detecția DP-urilor Feyree, scalările (0,1 kW → W, 0,1 A → A, 0,1 kWh), decizia de control cu histerezis, topic-urile publicate și comenzile executate.

**Neverificat (necesită hardware):**

- citirea efectivă a registrelor pe invertor (RS-485) — depinde de model/baudrate/firmware;
- comunicarea BLE cu JK BMS și cu logger-ul invertorului;
- handshake-ul Tuya local cu stația ta Feyree (de aceea `discover_feyree.py` detectează DP-urile la prima rulare, în loc să presupună).

---

## 10. Recomandări practice

1. **Începe cu `discover_feyree.py`** — confirmă DP-urile înainte să te bazezi pe automatizare.
2. **Aplică setările din ghid prin UI**, nu de mână: CSO (0) + SBU (2), SecEPS 95/90 %, revenire rețea 15 %, revenire baterie 40 %.
3. **Pornește cu trepte mici** (10–13 A) și urmărește surplusul real înainte să lași sistemul să urce la 32 A.
4. **Păstrează bateria casei la ≥ 95 %** înainte de încărcarea mașinii: la tarif unic de 1,20 RON/kWh, a scoate bateria casei în mașină înseamnă să plătești ~1,35 RON/kWh echivalent (pierderi DC-AC-DC ≈ 11 %).
5. **Lanțul de siguranță rămâne:** CEE 32 A, CYY-F 3×6 mm², curba C 32 A, RCBO tip A 30 mA, N-PE bonding activat pe invertor.

---

## 11. Fișiere livrate

```
PulseGrid-v34-sandisolar-feyree.html          interfața adaptată (deschide direct în browser)
bridge/pulsegrid_bridge.py                     puntea: invertor + JK BMS + Feyree → MQTT
bridge/sandisolar_map.py                       harta de registre (adaptată din vsajer/sandisolar-ha, MIT)
bridge/discover_feyree.py                      descoperire DP-uri + test de scriere
bridge/probe_jkbms.py                          probă BLE pentru JK BMS (frame-uri, CRC, valori) + scanare
bridge/config.json.template                    configurație de pornire
bridge/pulsegrid-bridge.service                serviciu systemd pentru punte
bridge/pulsegrid-web.service                   serviciu systemd pentru serverul static (alternativă la nginx)
bridge/pulsegrid-mosquitto.conf                broker cu WebSocket + autentificare
bridge/pulsegrid.acl                            ACL-uri (utilizatori: pulsegrid, bridge)
bridge/setup_broker.sh                          creează parolele și activează ACL-urile
bridge/pulsegrid-nginx.conf                     nginx servește HTML-ul (+ exemplu wss://)
Ghid_Adaptare_PulseGrid_SANDISOLAR_Feyree.md   acest document
```

*Atribuire: harta de registre este adaptată din [vsajer/sandisolar-ha](https://github.com/vsajer/sandisolar-ha) (MIT, © 2026 Vláďa Šajer); maparea DP-urilor Feyree din [evcc](https://github.com/evcc-io/evcc) și [tuya-local](https://github.com/make-all/tuya-local) (MIT); protocolul Bluetooth LE al JK BMS din [syssi/esphome-jk-bms](https://github.com/syssi/esphome-jk-bms) (MIT).*
