#!/usr/bin/env python3
"""Pomiary WiFi w terenie bez ekranu: wciśnięcie przycisku (GPIO17) = pomiar w kolejnym punkcie.

Użycie na Pi (przed wyjściem w teren, np. przez SSH z laptopa):
    sudo python3 pomiar_przycisk.py <IP_serwera_iperf> <srodowisko> [odleglosci]
Przykład:
    sudo python3 pomiar_przycisk.py 192.168.43.120 zewnatrz 1,5,10,15,20,30,40,50,60,80,100

Każde wciśnięcie przycisku: pomiar dla następnej odległości z listy (RSSI, straty, RTT, przepływność).
Zielona dioda ACT na Pi: miga szybko w trakcie pomiaru, potem 3 długie mignięcia = gotowe, można iść dalej.
Wyniki dopisywane do wyniki_wifi.csv (ten sam format co pomiar_wifi.sh).
sudo jest potrzebne tylko do sterowania diodą ACT.
"""
import json
import os
import re
import subprocess
import sys
import time

from gpiozero import Button

SERWER = sys.argv[1]
SROD = sys.argv[2]
ODLEGLOSCI = (sys.argv[3] if len(sys.argv) > 3 else "1,5,10,15,20,30,40,50,60,80,100").split(",")
PLIK = "wyniki_wifi.csv"
DIODA = "/sys/class/leds/ACT"


def dioda(tryb):
    try:
        if tryb == "miga":
            open(f"{DIODA}/trigger", "w").write("timer")
        else:
            open(f"{DIODA}/trigger", "w").write("none")
            open(f"{DIODA}/brightness", "w").write("1" if tryb == "on" else "0")
    except OSError:
        pass


def gotowe():
    for _ in range(3):
        dioda("on"); time.sleep(0.6)
        dioda("off"); time.sleep(0.4)


def pomiar(odl):
    link = subprocess.run(["iw", "dev", "wlan0", "link"], capture_output=True, text=True).stdout
    rssi = (re.search(r"signal:\s*(-?\d+)", link) or [None, "brak"])[1]
    ping = subprocess.run(["ping", "-c", "50", "-i", "0.2", "-q", SERWER], capture_output=True, text=True).stdout
    straty = (re.search(r"([\d.]+)% packet loss", ping) or [None, "100"])[1]
    rtt = (re.search(r"= [\d.]+/([\d.]+)/", ping) or [None, "brak"])[1]
    try:
        wynik = subprocess.run(["iperf3", "-c", SERWER, "-t", "5", "-J"], capture_output=True, text=True, timeout=20).stdout
        mbps = round(json.loads(wynik)["end"]["sum_received"]["bits_per_second"] / 1e6, 2)
    except Exception:
        mbps = "brak"
    nowy = not os.path.exists(PLIK)
    with open(PLIK, "a") as f:
        if nowy:
            f.write("czas;srodowisko;odleglosc_m;przeszkody;rssi_dBm;straty_proc;rtt_sr_ms;przeplywnosc_Mbps\n")
        linia = f"{time.strftime('%H:%M:%S')};{SROD};{odl};brak;{rssi};{straty};{rtt};{mbps}"
        f.write(linia + "\n")
    print(linia, flush=True)


przycisk = Button(17)
print(f"Gotowy. Punkty: {', '.join(ODLEGLOSCI)} m. Wciśnij przycisk w pierwszym punkcie.", flush=True)
gotowe()
for odl in ODLEGLOSCI:
    przycisk.wait_for_press()
    dioda("miga")
    pomiar(odl)
    gotowe()
print("Koniec listy punktów.")
