# Węzeł na Raspberry Pi: czyta czujniki i wysyła pomiary na serwer (HTTP albo mTLS)
import json
import os
import random
import socket
import sys
import threading
import time
import urllib.request

import czujniki

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

KATALOG = os.path.dirname(os.path.abspath(__file__))
PLIK_KONF = os.path.join(KATALOG, sys.argv[1] if len(sys.argv) > 1 else "konfiguracja.json")
with open(PLIK_KONF) as f:
    KONF = json.load(f)
NAZWA = os.path.splitext(os.path.basename(PLIK_KONF))[0]
PLIK_BUFORA = os.path.join(KATALOG, "bufor.jsonl" if NAZWA == "konfiguracja" else f"bufor_{NAZWA}.jsonl")
PLIK_SEQ = os.path.join(KATALOG, "seq.txt" if NAZWA == "konfiguracja" else f"seq_{NAZWA}.txt")

def _sciezka(p):
    return p if os.path.isabs(p) else os.path.join(KATALOG, p)


TLS = None
if KONF["serwer"].startswith("https://"):
    import tls_pbl3
    TLS = tls_pbl3.kontekst_klienta(_sciezka(KONF["tls_cert"]), _sciezka(KONF["tls_klucz"]),
                                    _sciezka(KONF["tls_ca"]))

po_odczycie = []
zdarzenie = threading.Event()  # płomień -> wyślij od razu
odpowiedz_serwera = {}


def przygotuj_jeden(rodzaj):
    if rodzaj == "pms7003":
        return czujniki.PMS7003(KONF.get("port_pms", "/dev/serial0")).odczyt
    if rodzaj == "ky026":
        return czujniki.KY026(KONF.get("plomien_gpio", 27), KONF.get("plomien_aktywny_niski", True),
                              przy_zdarzeniu=zdarzenie.set).odczyt
    if rodzaj == "pir":
        return czujniki.PIR(KONF.get("pir_gpio", 23)).odczyt
    if rodzaj == "bme280":
        return czujniki.BME280Czujnik(os.path.join(KATALOG, "..", "czujnik_bme_przycisk_pi")).odczyt
    if rodzaj == "ccs811":
        ccs = czujniki.CCS811()
        po_odczycie.append(ccs.kompensuj)
        return ccs.odczyt
    if rodzaj == "symulacja":
        return czujniki.Symulacja(KONF.get("plik_pozaru", "/tmp/pbl3_pozar")).odczyt
    if rodzaj == "gpio":
        from gpiozero import DistanceSensor
        czujnik = DistanceSensor(echo=24, trigger=23, max_distance=4)
        return lambda: {"odleglosc_cm": round(czujnik.distance * 100, 1)}
    if rodzaj == "serial":
        import serial
        port = serial.Serial(KONF.get("port_serial", "/dev/ttyACM0"), 115200, timeout=3)

        def odczyt():
            linia = port.readline().decode(errors="ignore").strip()
            try:
                dane = json.loads(linia)
            except json.JSONDecodeError:
                return None
            dane.pop("id", None)
            dane.pop("seq", None)
            return dane
        return odczyt
    if rodzaj == "losowy":
        return lambda: {"odleglosc_cm": round(random.uniform(5, 200), 1)}
    raise ValueError(f"nieznany czujnik: {rodzaj}")


def przygotuj_czujniki():
    rodzaje = KONF.get("czujniki") or KONF.get("czujnik", "losowy")
    if isinstance(rodzaje, str):
        rodzaje = ["losowy" if rodzaje == "symulacja" else rodzaje]
    odczyty = []
    for r in rodzaje:
        try:
            odczyty.append(przygotuj_jeden(r))
            print(f"czujnik {r}: OK")
        except Exception as e:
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
        for f in po_odczycie:
            f(wynik)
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
    if TLS:
        _, odp = tls_pbl3.wyslij(KONF["serwer"], tresc, naglowki, TLS, KONF.get("tls_nazwa_serwera"))
    else:
        with urllib.request.urlopen(urllib.request.Request(KONF["serwer"], tresc, naglowki), timeout=5) as o:
            odp = o.read()
    try:
        odpowiedz_serwera.update(json.loads(odp or b"{}"))
    except ValueError:
        pass


def oproznij_bufor():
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
    przycisk_ref.append(przycisk)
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
    print("Szyfrowanie:", f"mTLS (TLS 1.3), odbiorca: {KONF.get('tls_nazwa_serwera')}" if TLS
          else "BRAK (zwykłe HTTP)")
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
                # alarm z serwera, lokalnie tylko gdy serwer nieosiągalny
                buzzer.ustaw(bool(odpowiedz_serwera.get("alarm")) if polaczony
                             else bool(dane.get("plomien")))
        time.sleep(0.05)


if __name__ == "__main__":
    main()
