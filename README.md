# PulseGrid

Monitorizare si control pentru un sistem foto-voltai cu **invertor hibrid SANDISOLAR SD-PRO-48120WP-EU** (48 V / 12 kW),
**baterie JK BMS** (Bluetooth LE) si **statie de incarcare Feyree Type2 32 A / 7 kW**, rulate de pe un
**Raspberry Pi Zero 2 W** si accesibile din orice browser prin IP-ul public al Pi-ului.

Interfata este **romana**, intr-un singur fisier HTML autonom (fara CDN, fara biblioteci externe).

![scena](assets/pulsegrid-house.jpg)

## Arhitectura

```
  SANDISOLAR (Modbus RTU RS485)  ─┐
  JK BMS (BLE)                   ─┼─>  puntea Python (Pi)  ──MQTT──>  browser (client MQTT pur)
  Feyree (Tuya local)            ─┘            │
                                            nginx :  ->  WebSocket /mqtt
```

Browserul nu poate vorbi direct cu Modbus RS485, cu BLE sau cu protocolul Tuya local, iar Web Bluetooth
cere HTTPS. De aceea **puntea de pe Pi este obligatorie**: ea citeste echipamentele si publica pe MQTT.
Aplicatia web este doar un client MQTT.

## Continut

| Cale | Ce este |
|---|---|
| `PulseGrid-v35-sandisolar-feyree.html` | aplicatia completa, un singur fisier (imaginea scenei este embedata base64) |
| `assets/pulsegrid-house.jpg` | ilustrația scenei (inlocuibila; se regenereaza si se re-embed-eaza) |
| `bridge/` | puntea Python, serviciile systemd, mosquitto, nginx, ACL-urile |
| `docs/` | ghidul scurt de utilizare + ghidul de adaptare hardware (harta de registre, BLE) |
| `scripts/` | scripturi de ajutor |

## Instalare pe Raspberry Pi

```bash
sudo apt install python3-venv
mkdir -p /home/pi/pg_bridge /home/pi/pulsegrid
cd /home/pi/pg_bridge && cp bridge/* . && python3 -m venv venv
./venv/bin/pip install pymodbus bleak tinytuya paho-mqtt
cp config.json.template config.json && nano config.json   # parola MQTT, portul RS485, MAC-ul Feyree

# broker + ACL
sudo cp pulsegrid-mosquitto.conf /etc/mosquitto/conf.d/
sudo bash setup_broker.sh && sudo systemctl restart mosquitto

# web
sudo cp pulsegrid-nginx.conf /etc/nginx/sites-available/pulsegrid
sudo ln -s /etc/nginx/sites-available/pulsegrid /etc/nginx/sites-enabled/
cp PulseGrid-v35-sandisolar-feyree.html /home/pi/pulsegrid/
sudo systemctl enable --now pulsegrid-bridge
```

Din internet: redirectioneaza portul 80 (sau 443) catre Pi si foloseste `ws://IP-PUBLIC/mqtt`
(nginx termina WebSocket-ul, deci nu mai trebuie deschis 9001).

## Securitate

- parola brokerului este **obligatorie**; utilizatorul `pulsegrid` scrie **doar** pe `pulsegrid/cmd/#`;
- pentru HTTPS cu certificat: `sudo certbot --nginx -d domeniu.ro` si apoi `wss://domeniu.ro/mqtt`;
- `config.json` (parole, chei Feyree, MAC BMS) nu intră în repo — vezi `.gitignore`.

## Ce nu e verificat încă pe hardware

Citirea reală din invertor, de la stația Feyree și conexiunea BLE cu BMS-ul depind de echipamentul tau.
Prima verificare pe Pi: `probe_jkbms.py --scan` și `discover_feyree.py`.

## Licenta

Adaug-o aici.
