"""Test wszystkich czujników Pi Zero W BEZ serwera (co 1 s wypisuje odczyty). Ctrl+C kończy.

python3 test_czujnikow_zero.py     (bierze piny z konfiguracja_pi_zero.json)

Na starcie buzzer piszczy 1 s (sprawdzenie). Przybliż zapalniczkę do KY-026, pomachaj ręką przed PIR,
dmuchnij dymem (np. zgaszona zapałka) w CCS811, wciśnij przycisk.
"""
import json
import os
import time

import czujniki

KATALOG = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(KATALOG, "konfiguracja_pi_zero.json")) as f:
    K = json.load(f)


def sprobuj(nazwa, f):
    try:
        c = f()
        print(f"{nazwa}: OK")
        return c
    except Exception as e:
        print(f"{nazwa}: BŁĄD -> {e}")
        return None


ky = sprobuj("KY-026 (płomień)", lambda: czujniki.KY026(K.get("plomien_gpio", 27), K.get("plomien_aktywny_niski", True)))
pir = sprobuj("PIR HC-SR501", lambda: czujniki.PIR(K.get("pir_gpio", 23)))
ccs = sprobuj("CJMCU-811 / CCS811 (I2C)", lambda: czujniki.CCS811())
buz = sprobuj("buzzer", lambda: czujniki.Buzzer(K.get("buzzer_gpio", 18), K.get("buzzer_aktywny_niski", False), K.get("buzzer_pasywny", False)))
if buz:
    buz.test(1)
    print("  (buzzer piszczał 1 s? cisza: spróbuj \"buzzer_pasywny\": true; piszczy CAŁY CZAS: \"buzzer_aktywny_niski\": true)")
if K.get("przycisk_gpio") is not None:
    from gpiozero import Button
    przycisk = Button(K["przycisk_gpio"])
    przycisk.when_pressed = lambda: print(">>> PRZYCISK WCIŚNIĘTY <<<")
if ky:
    print(f"  KY-026: napięcie na DO = {int(ky.we.pin.state)}, plomien = {int(ky.we.is_active)}."
          " Bez ognia ma być plomien = 0. Jeśli bez ognia jest 1: pokręć potencjometrem na module,"
          " a gdy nie pomaga, zmień plomien_aktywny_niski w konfiguracji")
print("PIR po włączeniu zasilania potrzebuje ok. 1 min, zanim zacznie działać stabilnie.\n")

while True:
    wynik = {}
    for c in (ky, pir, ccs):
        if c:
            try:
                wynik.update(c.odczyt())
            except OSError as e:
                wynik["blad"] = str(e)
    print(time.strftime("%H:%M:%S"), wynik)
    time.sleep(1)
