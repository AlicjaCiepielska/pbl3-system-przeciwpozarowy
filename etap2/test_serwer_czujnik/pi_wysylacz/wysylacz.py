"""Węzeł na Raspberry Pi: czyta czujniki i wysyła pomiary na serwer w domu (przez internet).

Uruchomienie:  python3 wysylacz.py konfiguracja_pi_zero.json  (Pi Zero W: prawdziwe czujniki)
               python3 wysylacz.py konfiguracja_pi4.json      (Pi 4: czujniki symulowane)

Pola pliku konfiguracji:
  serwer       adres serwera, np. http://100.x.y.z:5000/dane (Tailscale)
  klucz        ten sam co PBL3_KLUCZ na serwerze ("" = bez klucza)
  id           nazwa tego węzła
  pomieszczenie  nazwa pomieszczenia; serwer łączy (fuzja) sygnały z jednego pomieszczenia
  czujniki     lista, np. ["ky026", "pir", "ccs811"] albo ["symulacja"]:
               "ky026"     -> płomień, wyjście DO na plomien_gpio (domyślnie 27)
               "pir"       -> ruch HC-SR501 na pir_gpio (domyślnie 23)
               "ccs811"    -> CJMCU-811: TVOC i eCO2 na I2C (WAK do GND!)
               "symulacja" -> realistyczne wartości czujników + scenariusz pożaru
                              (plik_pozaru, domyślnie /tmp/pbl3_pozar; patrz pozar.sh)
  okres_s      co ile sekund pomiar
  przycisk_gpio  (opcjonalnie) GPIO przycisku, np. 17: wciśnięcie = natychmiastowy alarm ręczny
  buzzer_gpio    (opcjonalnie) GPIO buzzera, np. 18: piszczy, gdy SERWER odpowie, że jest alarm
                 (a gdy serwer nieosiągalny, a czujnik widzi płomień: alarm lokalny)

Gdy nie ma internetu (zmiana WiFi, brak zasięgu), pomiary czekają w pliku bufor.jsonl
i są dosyłane po kolei, jak tylko serwer znów odpowiada. Nic nie ginie po restarcie Pi.
"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

import czujniki

KATALOG = os.path.dirname(os.path.abspath(__file__))
PLIK_KONF = os.path.join(KATALOG, sys.argv[1] if len(sys.argv) > 1 else "konfiguracja_pi_zero.json")
with open(PLIK_KONF) as f:
    KONF = json.load(f)
# osobny bufor i licznik seq dla każdego pliku konfiguracji
NAZWA = os.path.splitext(os.path.basename(PLIK_KONF))[0]
PLIK_BUFORA = os.path.join(KATALOG, f"bufor_{NAZWA}.jsonl")
PLIK_SEQ = os.path.join(KATALOG, f"seq_{NAZWA}.txt")

zdarzenie = threading.Event()   # ustawiane przez płomień: wyślij pomiar od razu, nie czekaj okres_s
odpowiedz_serwera = {}          # ostatnia odpowiedź serwera, np. {"ok": true, "alarm": false}


def przygotuj_jeden(rodzaj):
    if rodzaj == "ky026":
        return czujniki.KY026(KONF.get("plomien_gpio", 27), KONF.get("plomien_aktywny_niski", True),
                              przy_zdarzeniu=zdarzenie.set).odczyt
    if rodzaj == "pir":
        return czujniki.PIR(KONF.get("pir_gpio", 23)).odczyt
    if rodzaj == "ccs811":
        return czujniki.CCS811().odczyt
    if rodzaj == "symulacja":
        return czujniki.Symulacja(KONF.get("plik_pozaru", "/tmp/pbl3_pozar")).odczyt
    raise ValueError(f"nieznany czujnik: {rodzaj}")


def przygotuj_czujniki():
    rodzaje = KONF["czujniki"]
    odczyty = []
    for r in rodzaje:
        try:
            odczyty.append(przygotuj_jeden(r))
            print(f"czujnik {r}: OK")
        except Exception as e:  # jeden zepsuty czujnik nie zatrzymuje reszty
            print(f"czujnik {r}: BŁĄD ({e}), pomijam")

    def odczyt():
        wynik = {}
        for f in odczyty:
            try:
                dane = f()
            except OSError as e:
                dane = {"blad": str(e)}
            if dane:
                wynik.update(dane)
        return wynik or None
    return odczyt


def wczytaj_seq():
    try:
        with open(PLIK_SEQ) as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def wyslij(pomiar):
    naglowki = {"Content-Type": "application/json"}
    if KONF.get("klucz"):
        naglowki["X-Klucz"] = KONF["klucz"]
    tresc = json.dumps(pomiar).encode()
    with urllib.request.urlopen(urllib.request.Request(KONF["serwer"], tresc, naglowki), timeout=5) as o:
        odp = o.read()
    try:
        odpowiedz_serwera.update(json.loads(odp or b"{}"))
    except ValueError:
        pass


def oproznij_bufor():
    """Dosyła zaległe pomiary w kolejności; zatrzymuje się na pierwszym błędzie."""
    if not os.path.exists(PLIK_BUFORA):
        return True
    with open(PLIK_BUFORA) as f:
        zalegle = [l for l in f if l.strip()]
    wyslane = 0
    try:
        for linia in zalegle:
            wyslij(json.loads(linia))
            wyslane += 1
    except OSError as e:
        print(f"serwer niedostępny ({e}), w buforze: {len(zalegle) - wyslane}")
    with open(PLIK_BUFORA, "w") as f:
        f.writelines(zalegle[wyslane:])
    if wyslane > 1:
        print(f"dosłano {wyslane - 1} zaległych pomiarów")
    return wyslane == len(zalegle)


def przygotuj_przycisk():
    """Zwraca funkcję mówiącą, czy od ostatniego sprawdzenia wciśnięto przycisk."""
    if KONF.get("przycisk_gpio") is None:
        return lambda: False
    from gpiozero import Button
    przycisk = Button(KONF["przycisk_gpio"])
    wcisniety = []
    przycisk.when_pressed = lambda: wcisniety.append(1)

    def sprawdz():
        byl = bool(wcisniety)
        wcisniety.clear()
        return byl
    przycisk_ref.append(przycisk)  # trzymamy referencję, żeby obiekt nie zniknął
    return sprawdz


przycisk_ref = []


def main():
    odczyt = przygotuj_czujniki()
    alarm_wcisniety = przygotuj_przycisk()
    buzzer = czujniki.Buzzer(KONF["buzzer_gpio"], KONF.get("buzzer_aktywny_niski", False),
                            KONF.get("buzzer_pasywny", False)) \
        if KONF.get("buzzer_gpio") is not None else None
    seq = wczytaj_seq()
    print(f"Węzeł {KONF['id']} ({socket.gethostname()}), pomieszczenie: {KONF.get('pomieszczenie', '-')}, "
          f"serwer: {KONF['serwer']}")
    print("Przycisk alarmu:", f"GPIO{KONF['przycisk_gpio']}" if KONF.get("przycisk_gpio") is not None else "wyłączony")
    print("Buzzer:", f"GPIO{KONF['buzzer_gpio']}" if buzzer else "brak")
    nastepny_pomiar = 0
    while True:
        dane = None
        if alarm_wcisniety():
            print(">>> PRZYCISK WCIŚNIĘTY -> wysyłam ALARM <<<")
            dane = {"typ": "alarm", "zrodlo": "przycisk"}
        elif time.time() >= nastepny_pomiar or zdarzenie.is_set():
            if zdarzenie.is_set():
                print(">>> czujnik płomienia zadziałał -> wysyłam pomiar od razu <<<")
            zdarzenie.clear()
            dane = odczyt()
            nastepny_pomiar = time.time() + KONF.get("okres_s", 2)
        if dane is not None:
            seq += 1
            with open(PLIK_SEQ, "w") as f:
                f.write(str(seq))
            pomiar = {"id": KONF["id"], "seq": seq,
                      "czas_pomiaru": time.strftime("%Y-%m-%d %H:%M:%S"), **dane}
            if KONF.get("pomieszczenie"):
                pomiar["pomieszczenie"] = KONF["pomieszczenie"]
            with open(PLIK_BUFORA, "a") as f:
                f.write(json.dumps(pomiar) + "\n")
            polaczony = oproznij_bufor()
            if polaczony:
                print("wysłano", pomiar, "| alarm na serwerze:", odpowiedz_serwera.get("alarm", "?"))
            if buzzer:
                # alarm wystawia serwer (węzeł centralny); lokalnie tylko gdy serwer nieosiągalny
                buzzer.ustaw(bool(odpowiedz_serwera.get("alarm")) if polaczony
                             else bool(dane.get("plomien")))
        time.sleep(0.05)


if __name__ == "__main__":
    main()
