"""Test BME280/BMP280 (I2C) i przycisku (GPIO17) na Raspberry Pi, bez serwera.

Przygotowanie (raz):
  sudo raspi-config  -> Interface Options -> I2C -> Enable
  sudo apt install -y python3-smbus2 i2c-tools
  i2cdetect -y 1     -> w tabeli powinno być 76 albo 77
Uruchomienie:  python3 test_bme_przycisk.py   (Ctrl+C kończy)
"""
import time

from gpiozero import Button

from bme280 import BME280

czujnik = BME280()
print(f"Znaleziono {czujnik.model} pod adresem 0x{czujnik.adres:02x}")
if czujnik.model == "BMP280":
    print("To BMP280: mierzy temperaturę i ciśnienie, bez wilgotności.")

przycisk = Button(17)  # wbudowany pull-up, przycisk zwiera GPIO17 do GND
przycisk.when_pressed = lambda: print(">>> PRZYCISK WCIŚNIĘTY <<<")

while True:
    print(czujnik.odczyt())
    time.sleep(1)
