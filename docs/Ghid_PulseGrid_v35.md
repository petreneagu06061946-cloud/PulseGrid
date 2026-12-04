# PulseGrid v35 — ghid scurt

Sistem complet pentru **SANDISOLAR SD-PRO-48120WP-EU** + **JK BMS (Bluetooth LE)** + **Feyree Type2 32 A / 7 kW**, rulat de pe un Raspberry Pi Zero 2 W și accesat din orice browser.

Ghidul e pentru versiunea **rescrisă de la zero**. Referințele hardware (harta de registre, protocolul BLE, sursele GitHub) rămân în **Ghid_Adaptare_PulseGrid_SANDISOLAR_Feyree.md**.

---

## 1. Ce este nou în v35

| Înainte (v34) | Acum (v35) |
|---|---|
| 742 KB, cu cod Deye, Solar Assistant, demo, istoric, 8 pagini | **52 KB**, un singur fișier, fără dependințe externe |
| client MQTT din CDN (mqtt.js) | **client MQTT 3.1.1 scris de la zero** (CONNECT/SUBSCRIBE/PUBLISH/PING) — funcționează și fără internet |
| pagini: Acasă, istoric, baterie, meniu, setări, prognoză | **3 pagini**: Acasă · Baterie · EV |
| card de stare + formular de conectare în pagină | **un singur formular** la prima pornire; apoi conectare automată |
| grila de celule cu valori simulate | **celule reale** din BMS, titlu dinamic „Celule BMS (N)" |
| fără prognoză solară | **vreme pe 10 zile + predicție solară pentru 10 kWp** |

Nu mai există cod Deye, nici referințe la Solar Assistant. Puntea publică și în continuare topicurile legacy `solar_assistant/…`, dar aplicația nu se mai abonază la ele.

---

## 2. Cele patru pagini

### Acasă
1. **Scena casei** — ilustrație 3D a casei (panouri PV pe acoperiș — **două șiruri, Pv1 pe garaj și Pv2 pe acoperișul principal** —, **invertorul montat sus, pe perete**, **bateria așezată pe sol, sub invertor, cu același design ca stația de încărcare**, mașina în garaj, **stația Feyree pe peretele din stânga garajului**, **stâlp de rețea mic în dreapta jos**). Valorile stau în **carduri glassmorphism** (fundal semi-transparent + blur, iconiță colorată pe categorie: auriu pentru PV, alb pentru casă, cyan pentru stația EV, verde pentru baterie, violet pentru rețea), legate de componentă prin **linii curbe punctate colorate cu glow**; cardul Baterie are și **inel SOC** cu procentul în centru (panouri PV pe acoperiș — **două șiruri, Pv1 pe garaj și Pv2 pe acoperișul principal** —, **invertorul montat sus, pe perete**, **bateria așezată pe sol, sub invertor, cu același design ca stația de încărcare**, mașina în garaj, **stația Feyree pe peretele din stânga garajului**, **stâlp de rețea mic în dreapta jos**) cu **linii de ghidaj** către fiecare componentă și valoarea live deasupra: Panouri PV, Casă, Stație EV, Baterie, Rețea. Sub fiecare valoare stă starea în cuvinte (Producând, Se descarcă, Export, Idle). Liniile se aprind și devin animate când pe circuit există putere, iar săgeata de pe baterie și rețea se întoarce când sensul se inversează.
2. **Patru carduri** sub scenă: curentul de încărcare EV (se poate comuta direct de aici), energia rămasă în baterie în kWh cu bara de segmente, energia EV din sesiunea curentă și energia EV de azi (măsurată local).
3. **6 valori** — producție PV, consum casă, rețea, SOC, putere baterie, ieșire 2 (EPS).
4. **Vreme & soare · 10 zile** — vezi secțiunea 4.
5. **Invertor** — PV total, sarcină, rețea, SOC, tensiuni/curenți pe șiruri, tensiune baterie, temperatură, stare (Funcționare / Defect / Avertisment). În „Priorități & praguri" se scriu cei patru parametri: prioritate de încărcare (reg. 181), prioritate de sursă (reg. 182), pragurile de ieșire 2 și pragurile de revenire la rețea / baterie.

### Baterie
- inel cu SOC + tensiune, curent, temperatură, SOH, cicluri, capacitate rămasă;
- eticheta „balansare activă" când BMS-ul raportează balansarea;
- cardul **„Bluetooth · JK BMS"** — butonul **„Scanează Bluetooth"**, lista de dispozitive găsite (nume, MAC, semnal) și conectarea prin atingere;
- **grila de celule** cu tensiunea și rezistența internă reale, și Δ max față de medie.

### EV
- putere, curent, tensiune, energie de sesiune, temperatura, starea (Încarcă / Fără vehicul / Finalizat…);
- selector de curent 6–32 A (setarea se vede marcată);
- **Pornește / Oprește** și **„Forțează încărcarea din rețea"**.

### Flux
- **schemă radială** a fluxului energetic: șirurile PV → TOTAL PV → Inverter → consumatori, cu bateria și rețeaua dedesubt;
- fiecare nod e un **card glass** cu iconiță colorată pe categorie: auriu pentru PV, alb pentru casă, cyan pentru stația EV, verde pentru baterie, violet pentru rețea;
- **cablurile arată sensul real**: săgeată la capătul primitor și puncte luminoase care se deplasează în funcție de putere; bateria se aprinde cyan la încărcare și portocaliu la descărcare, rețeaua roșu la import și verde la export;
- valorile sunt live: **STRING 1 / STRING 2** cu V și A per șir, **TOTAL PV**, **Inverter** cu tensiune, curent și temperatură, **Casă**, **Stație EV**, **Baterie** cu inel SOC și kWh + puterea cu semn, **Rețea** cu import/export;
- **layout radial și pe telefon** (carduri compacte, cadran mai înalt) — nu se reflowuiește într-o listă verticală.

---

## 2 bis. Mod demo și animația de flux

**Mod demo** (butonul „demo” din antet): aplicația pornește automat în demo dacă brokerul nu e configurat, ca să poată fi văzut efectiv. Simularea e coerentă, nu haotică:

- **PV** se calculează din **prognoza reală Open-Meteo** pentru locația ta, cu aceeași formulă ca în estimarea zilnică (GTI × kWp × 78%), deci „azi” arată exact ce va da instalația;
- consumul casei variază după oră (seara mai mare);
- surplusul încărcă bateria până la 95%, deficitul o descarcă până la 15% și apoi cere de la rețea;
- stația EV încarcă când mașina e conectată și SOC-ul e sub 85%.

Pentru previzualizare la altă oră: adaugă `?h=13` în adresa paginii (oră 0–23).

**Animația de flux energetic** — particule tip cometă (cap luminos cu halo + coadă care se estompează) peste imaginea casei, pe 5 trasee:

| Traseu | Sens | Culoare |
|---|---|---|
| Panouri PV → invertor | unidirecțional | auriu |
| invertor ↔ baterie | bidirecțional | cyan la încărcare, portocaliu la descărcare |
| invertor → casă | unidirecțional | alb-albstru |
| invertor ↔ rețea | bidirecțional | verde la export, roșu la import |
| invertor → stație EV | unidirecțional | cyan |

Direcția, culoarea, viteza și numărul de comete se calculează în fiecare cadru din valorile live în W: la 500 W trece o cometă lentă, la 5000 W trec mai multe, rapide; traseele inactive nu au particule, doar o linie discretă.

**Layout-ul scenei și cum îl ajustezi.** Ilustrația (`pulsegrid-house.jpg`) are 880×1184 px, iar scena folosește un raport 15/16 cu `object-position: 50% 12%`. Pozițiile sunt date în **procente** din dreptunghiul scenei, ca să rămână corecte pe orice ecran:

| Element | Punct (x %, y %) |
|---|---|
| Panouri **Pv1** (șirul de pe garaj) | 25,7 / 49,5 |
| Panouri **Pv2** (acoperișul principal) | 69,1 / 49,2 |
| **Invertor (sus, pe perete)** | 52,6 / 59,5 |
| **Baterie (pe sol, sub invertor)** | 46,4 / 67,3 |
| Consumatori (ferestre dreapta) | 86,6 / 64,4 |
| **Rețea (baza stâlpului, dreapta jos)** | 96,4 / 76,5 |
| **Stație Feyree (perete stâng garaj)** | 8,2 / 63,5 |

Cele 6 trasee Bézier ale cometelor sunt definite în obiectul `FX.paths`, tot în procente (`p:[[x,y],[…]]`):

| Traseu | Puncte |
|---|---|
| Pv2 → invertor | 69,1/49,2 → 68/54 → 61/57 → 52,6/59,5 |
| Pv1 → invertor | 25,7/49,5 → 32/53 → 44/56 → 52,6/59,5 |
| invertor ↔ baterie | 52,6/59,5 → 54/62 → 50/65,5 → 46,4/67,3 |
| invertor → casă | 52,6/59,5 → 64/60 → 76/62 → 86,6/64,4 |
| invertor ↔ rețea | 52,6/59,5 → 66/70 → 84/76 → 96,4/76,5 |
| invertor → stație EV | 52,6/59,5 → 42/60 → 22/62 → 8,2/63,5 |

Viteza unei comete e `0.028 + scale × 0.22` trasee/secundă (scale = putere/6000, plafonat la 1), iar numărul de comete pe traseu este `1…3`. Traseele lungi (baterie, EV, rețea) au fost lăsate mai lungi și mai late pentru ca particulele să nu se mai înghesuie.

## 3. Conectarea automată

| Componentă | Cum se conectează |
|---|---|
| **Invertor** | puntea de pe Pi îl citește pe Modbus RTU și publică pe MQTT → apare singur |
| **Feyree** | puntea îl citește pe protocolul Tuya local → apare singur |
| **JK BMS** | la pornire, dacă `jkbms.mac` e gol în config, puntea scanează BLE și **se conectează automat la primul dispozitiv al cărui nume începe cu „JK"**; altfel merge la MAC-ul fix din configurație |

Prima pornire a aplicației cere brokerul și parola (dialog). Ele se salvează în telefon și de fiecare dată aplicația se conectează singură. La fiecare conectare repornește automat scanarea BLE, ca să găsească BMS-ul.

Dacă BMS-ul nu se conectează automat, apasă **„Scanează Bluetooth"** și atinge dispozitivul dorit din listă.

---

## 4. Prognoza solară (cum e calculată)

**Sursă:** Open-Meteo (fără cheie API), hourly + daily, 10 zile, coordonate din formular (implicit Jilava; există și „Folosește poziția mea").

**Model:**
1. se cere **GTI** (iradianță pe planul înclinat) cu înclinarea aleasă (implicit 30°) și azimut 0° = **sud** — valoarea verificată: pe 21 iunie la Jilava, GTI zilnic 7,2 kWh/m² cu 30° spre sud vs 6,3 kWh/m² spre nord;
2. energia zilnică = Σ (GTI/1000) × kWp × **randament de sistem 78%** (invertoare + temperatură + murdărie + cabluri);
3. puterea orară = (GTI/1000) × kWp × 78%, din care se desenează curba zilei.

Pentru 10 kWp: o zi bună de iunie ≈ 55–58 kWh, o zi clară de decembrie ≈ 12–14 kWh. Sub curba zilei, aplicația arată și **cât din consumul măsurat** acoperă estimarea (consumul zilnic este măsurat de aplicație și păstrat local, 30 de zile).

> Setările: putere în kWp, înclinare în ° și locația se schimbă din formular; modelul folosește întotdeauna randamentul de 78%.

---

## 5. Instalarea pe Raspberry Pi

### 5.1 Puntea

```bash
sudo apt install python3-venv
mkdir -p /home/pi/pg_bridge && cd /home/pi/pg_bridge
# copiază fișierele din pulsegrid-bridge.zip aici
python3 -m venv venv
./venv/bin/pip install pymodbus bleak tinytuya paho-mqtt
cp config.json.template config.json
nano config.json        # completează: parola MQTT, portul RS485, MAC-ul Feyree
```

Verifică conexiunile înainte de a porni serviciul:

```bash
./venv/bin/python probe_jkbms.py --scan          # caută BMS-ul
./venv/bin/python discover_feyree.py              # găsește device_id / local_key
```

### 5.2 Broker + interfață web

```bash
sudo cp pulsegrid-mosquitto.conf /etc/mosquitto/conf.d/
sudo bash setup_broker.sh          # creează utilizatorii și ACL-urile
sudo systemctl restart mosquitto

sudo cp pulsegrid-nginx.conf /etc/nginx/sites-available/pulsegrid
sudo ln -s /etc/nginx/sites-available/pulsegrid /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx

cp PulseGrid-v35-sandisolar-feyree.html /home/pi/pulsegrid/
sudo systemctl enable --now pulsegrid-bridge
```

### 5.3 Din internet

- în router, redirecționează **portul 80** (sau 443) către Pi;
- cu nginx, browserul poate folosi **`ws://IP-PUBLIC/mqtt`** (WebSocket proxuit de nginx) — nu mai trebuie deschis 9001;
- pentru HTTPS cu certificat: `sudo certbot --nginx -d domeniu.ro` → în aplicație `wss://domeniu.ro/mqtt`;
- parola brokerului e **obligatorie**: utilizatorul `pulsegrid` scrie doar pe `pulsegrid/cmd/#`, utilizatorul `bridge` publică datele.

---

## 6. Contractul MQTT

**Date (punte → aplicație):** `pulsegrid/<ns>/<cheie>/state` cu corpul `{"value": x, "ts": ms}`

| Namespace | Chei |
|---|---|
| `inverter` | pv_power, pv1/pv2 voltage+current+power, battery_voltage, battery_soc, battery_current, battery_power, battery_temp, battery_soh, battery_cycles, grid_power, grid_voltage, load_power, eps_power, temperature, inverter_status, fault_code, warning_code, *_energy_today, charge_priority, source_priority, sec_eps_*, *_recovery_soc |
| `bms` | battery_soc, battery_voltage, battery_current, battery_temp, battery_temp2, battery_soh, battery_cycles, battery_capacity, battery_remaining, balancing_current, balancer_active, mac, connected, scan_state, **devices**, **cells** |
| `ev` | state, state_label, charging, on, power, voltage, current, session_energy, balance_energy, setpoint, temp, online, max_set, work_mode |
| `control` | grid_force |

**Comenzi (aplicație → punte):** `pulsegrid/cmd/<acțiune>`

| Acțiune | Payload | Efect |
|---|---|---|
| `feyree/switch` | on / off | pornește / oprește încărcarea |
| `feyree/current` | 6…32 | curent de încărcare |
| `grid_force` | on / off | forțează încărcarea din rețea |
| `inverter/charge_priority` | 0…2 | reg. 181 |
| `inverter/source_priority` | 0,1,2,10 | reg. 182 |
| `inverter/sec_eps_on_soc` / `sec_eps_off_soc` | 0…100 | pragurile ieșirii 2 |
| `inverter/recovery_soc` | grid:15 / battery:40 | pragurile de revenire |
| `bms/scan` | 1 | scanează BLE |
| `bms/connect` | MAC | conectează BMS-ul țintă |

---

## 7. Ce verificat și ce nu

**Verificat:** clientul MQTT scris de la zero (handshake, autentificare, subscribe, publish, reconectare) împotriva unui broker real (aedes); toate cele 3 pagini randate cu date reținute; comenzile publicate corect pe topicuri; prognoza pe 10 zile cu date reale de la Open-Meteo; 9 teste pentru decoderul BLE al celulelor; 65+ teste de punte.

**Neverificat pe hardware:** lectura efectivă din invertorul SANDISOLAR și din stația Feyree (n-au fost disponibile aici) și conexiunea BLE reală cu BMS-ul — depind de echipamentul tău. Prima verificare pe Pi: `probe_jkbms.py --scan` și `discover_feyree.py`.
