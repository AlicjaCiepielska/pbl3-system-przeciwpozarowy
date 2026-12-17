"""Czujniki węzłów PBL3 (lekkie: tylko gpiozero i smbus2 z apt, bez pip).

Każda klasa ma metodę odczyt() zwracającą słownik z polami do wysłania na serwer.
Wspólne nazwy pól (takie same na Pi Zero W i Pi 4, żeby serwer liczył fuzję jednakowo):
  plomien           1 = czujnik widzi płomień   (KY-026, wyjście DO)
  ruch              1 = ktoś się ruszał         (PIR HC-SR501)
  tvoc_ppb, eco2_ppm                            (CJMCU-811 = CCS811)
  pm1, pm25, pm10   pył [µg/m³]                 (PMS7003, UART)
  temp_c, wilgotnosc_proc, cisnienie_hpa        (BME280)

Pi Zero W:  KY026, PIR, Buzzer, CCS811 (opcjonalnie PMS7003, BME280)
Pi 4:       Symulacja (realistyczne wartości, scenariusz pożaru na żądanie)
"""
import math
import os
import random
import threading
import time


class _WejscieZatrzask:
    """Wejście cyfrowe, które pamięta krótkie zdarzenia między odczytami (zatrzask)."""

    def __init__(self, gpio, aktywny_niski, pull_up, pole, przy_zdarzeniu=None):
        from gpiozero import DigitalInputDevice
        if pull_up is None:
            self.we = DigitalInputDevice(gpio, pull_up=None, active_state=not aktywny_niski)
        else:
            self.we = DigitalInputDevice(gpio, pull_up=pull_up)
        self.pole = pole
        self.zatrzask = False

        def aktywne():
            self.zatrzask = True
            if przy_zdarzeniu:
                przy_zdarzeniu()
        self.we.when_activated = aktywne

    def odczyt(self):
        stan = self.we.is_active or self.zatrzask
        self.zatrzask = False
        return {self.pole: int(stan)}


class KY026(_WejscieZatrzask):
    """Czujnik płomienia KY-026, wyjście DO (próg ustawia się potencjometrem na module).

    Moduł ma własny rezystor podciągający, więc pull_up=None. Na większości modułów
    DO = 0 przy płomieniu (aktywny_niski=True); test_czujnikow_zero.py pokaże, jak jest u Was.
    """

    def __init__(self, gpio=27, aktywny_niski=True, przy_zdarzeniu=None):
        super().__init__(gpio, aktywny_niski, None, "plomien", przy_zdarzeniu)


class PIR(_WejscieZatrzask):
    """HC-SR501: wyjście 3,3 V = ruch. Po włączeniu potrzebuje ok. 1 min na ustabilizowanie."""

    def __init__(self, gpio=23):
        super().__init__(gpio, False, False, "ruch")


class Buzzer:
    """Buzzer: sygnał przerywany = alarm.

    aktywny (pasywny=False): sam piszczy po podaniu napięcia, wystarczy stan wysoki/niski;
    pasywny (pasywny=True):  sam z siebie milczy, trzeba mu podać ton (PWM ok. 2 kHz).
    """

    def __init__(self, gpio=18, aktywny_niski=False, pasywny=False):
        self.pasywny = pasywny
        if pasywny:
            from gpiozero import PWMOutputDevice
            self.b = PWMOutputDevice(gpio, active_high=not aktywny_niski, frequency=2000)
        else:
            from gpiozero import Buzzer as _B
            self.b = _B(gpio, active_high=not aktywny_niski)
        self.wlaczony = False
        self._stop = threading.Event()

    def _pisk_pasywny(self):
        while not self._stop.is_set():
            self.b.value = 0.5          # wypełnienie 50% = ton 2 kHz
            if self._stop.wait(0.3):
                break
            self.b.value = 0
            self._stop.wait(0.2)
        self.b.value = 0

    def test(self, czas=1.0):
        """Ciągły pisk przez `czas` sekund (sprawdzenie podłączenia)."""
        if self.pasywny:
            self.b.value = 0.5
        else:
            self.b.on()
        time.sleep(czas)
        self.b.off()

    def ustaw(self, alarm):
        if alarm and not self.wlaczony:
            if self.pasywny:
                self._stop.clear()
                threading.Thread(target=self._pisk_pasywny, daemon=True).start()
            else:
                self.b.beep(on_time=0.3, off_time=0.2)
        elif not alarm and self.wlaczony:
            if self.pasywny:
                self._stop.set()
            else:
                self.b.off()
        self.wlaczony = alarm


class CCS811:
    """CJMCU-811 = CCS811: lotne związki organiczne TVOC [ppb] i szacowane eCO2 [ppm], I2C 0x5A/0x5B.

    Dym z tlącego się materiału daje szybki wzrost TVOC, często zanim pojawi się płomień.
    Pin WAK MUSI być zwarty do GND (inaczej układ śpi i nie odpowiada).
    CCS811 rozciąga zegar I2C (clock stretching), czego sprzętowe I2C Raspberry Pi nie lubi:
    w /boot/firmware/config.txt ustaw dtparam=i2c_arm_baudrate=10000.
    Nowy czujnik: pierwsze 48 h pracy = wygrzewanie; po każdym włączeniu ok. 20 min na ustabilizowanie.
    """

    def __init__(self, adres=None, magistrala=1):
        try:
            from smbus2 import SMBus
        except ImportError:
            from smbus import SMBus
        self.bus = SMBus(magistrala)
        self.adres = adres if adres is not None else self._znajdz_adres()
        if self.bus.read_byte_data(self.adres, 0x20) != 0x81:            # HW_ID
            raise RuntimeError(f"pod 0x{self.adres:02x} nie ma CCS811")
        if not self.bus.read_byte_data(self.adres, 0x00) & 0x10:         # STATUS.APP_VALID
            raise RuntimeError("CCS811 nie ma poprawnego firmware'u")
        if not self.bus.read_byte_data(self.adres, 0x00) & 0x80:         # FW_MODE: jeszcze bootloader
            self.bus.write_byte(self.adres, 0xF4)                        # APP_START
            time.sleep(0.1)
        self.bus.write_byte_data(self.adres, 0x01, 0x10)                 # MEAS_MODE: pomiar co 1 s
        self.ostatni = {}
        print(f"CCS811 pod 0x{self.adres:02x}")

    def _znajdz_adres(self):
        for adres in (0x5A, 0x5B):
            try:
                if self.bus.read_byte_data(adres, 0x20) == 0x81:
                    return adres
            except OSError:
                pass
        raise RuntimeError("nie widzę CCS811 pod 0x5A/0x5B: WAK do GND? I2C 10 kHz?")

    def odczyt(self):
        d = self.bus.read_i2c_block_data(self.adres, 0x02, 6)            # ALG_RESULT_DATA
        status = d[4]
        if status & 0x01:                                                # błąd
            kod = self.bus.read_byte_data(self.adres, 0xE0)
            return {"ccs_blad": f"0x{kod:02x}"}
        if status & 0x08:                                                # są nowe dane
            self.ostatni = {"eco2_ppm": (d[0] << 8) | d[1], "tvoc_ppb": (d[2] << 8) | d[3]}
        return dict(self.ostatni)

    def kompensuj(self, wynik):
        """Podaje CCS811 temperaturę i wilgotność (np. z BME280), żeby poprawić dokładność TVOC.

        Wywoływane po każdym odczycie z całym słownikiem pomiarów; bez temp_c i wilgotnosc_proc
        nic nie robi (CCS811 przyjmuje wtedy domyślne 25 °C i 50%).
        """
        temp, wilg = wynik.get("temp_c"), wynik.get("wilgotnosc_proc")
        if temp is None or wilg is None:
            return
        h = max(0, min(int(round(wilg * 512)), 0xFFFF))                # 1/512 %RH
        t = max(0, min(int(round((temp + 25) * 512)), 0xFFFF))         # 1/512 °C z przesunięciem 25
        try:
            self.bus.write_i2c_block_data(self.adres, 0x05, [h >> 8, h & 0xFF, t >> 8, t & 0xFF])  # ENV_DATA
        except OSError as e:
            print(f"CCS811: nie udało się ustawić kompensacji ({e})")


class PMS7003:
    """Czujnik pyłu PMS7003 na UART (9600 b/s), ramki 32 B zaczynające się od 0x42 0x4D.

    Wymaga pyserial (sudo apt install python3-serial) i włączonego UART (raspi-config,
    bez konsoli na porcie szeregowym). Zwraca stężenia „atmosferyczne” PM1/PM2.5/PM10 w µg/m³.
    """

    def __init__(self, port="/dev/serial0"):
        import serial
        self.port = serial.Serial(port, 9600, timeout=2)
        self.ostatni = {}

    def _ramka(self):
        for _ in range(64):                                              # szukamy nagłówka 0x42 0x4D
            if self.port.read(1) != b"\x42":
                continue
            if self.port.read(1) != b"\x4d":
                continue
            reszta = self.port.read(30)
            if len(reszta) != 30:
                return None
            ramka = b"\x42\x4d" + reszta
            if sum(ramka[:30]) & 0xFFFF != (ramka[30] << 8) | ramka[31]:   # suma kontrolna
                continue
            return ramka
        return None

    def odczyt(self):
        self.port.reset_input_buffer()                                   # bierzemy świeżą ramkę
        r = self._ramka()
        if r:
            self.ostatni = {"pm1": (r[10] << 8) | r[11], "pm25": (r[12] << 8) | r[13],
                            "pm10": (r[14] << 8) | r[15]}
        return dict(self.ostatni)


class BME280Czujnik:
    """Temperatura, wilgotność i ciśnienie z BME280 (sterownik bme280.py z czujnik_bme_przycisk_pi)."""

    def __init__(self, katalog_sterownika, adres=None, magistrala=1):
        import sys
        katalog = os.path.abspath(katalog_sterownika)
        if katalog not in sys.path:
            sys.path.insert(0, katalog)
        from bme280 import BME280
        self.czujnik = BME280(adres, magistrala)
        print(f"{self.czujnik.model} pod 0x{self.czujnik.adres:02x}")

    def odczyt(self):
        return self.czujnik.odczyt()


class Symulacja:
    """Udaje komplet czujników Pi Zero W (dla Pi 4, które nie ma prawdziwych czujników).

    Normalnie: pokój ok. 21-23 °C, wilgotność ok. 40%, PM2.5 kilka-kilkanaście µg/m³,
    czasem ruch. Gdy istnieje plik PLIK_POZARU (pozar.sh start), rozwija się pożar:
    po kilku s rośnie dym, po ok. 15 s czujnik widzi płomień, temperatura rośnie ok. 0,4 °C/s.
    Po usunięciu pliku (pozar.sh stop) wartości wracają powoli do normy.
    """

    def __init__(self, plik_pozaru="/tmp/pbl3_pozar"):
        self.plik = plik_pozaru
        self.t0 = time.time()
        self.t_poprz = self.t0
        self.temp = 21.5 + random.uniform(-0.5, 0.5)
        self.wilg = 40.0
        self.pm25 = 8.0
        self.tvoc = 60.0
        self.pozar_od = None

    def odczyt(self):
        teraz = time.time()
        dt = min(teraz - self.t_poprz, 10)
        self.t_poprz = teraz
        pozar = os.path.exists(self.plik)
        if pozar and self.pozar_od is None:
            self.pozar_od = teraz
            print(">>> SYMULACJA: start pożaru <<<")
        if not pozar and self.pozar_od is not None:
            self.pozar_od = None
            print(">>> SYMULACJA: koniec pożaru, wartości wracają do normy <<<")

        # wartości "spokojne" (dobowe wahanie + szum)
        temp_cel = 22.0 + 0.8 * math.sin((teraz - self.t0) / 600)
        pm_cel = 8 + 4 * math.sin((teraz - self.t0) / 300)
        wilg_cel = 40.0
        tvoc_cel = 60 + 30 * math.sin((teraz - self.t0) / 400)
        plomien = 0
        if self.pozar_od is not None:
            t = teraz - self.pozar_od
            temp_cel = min(22 + 0.4 * t, 80)          # ok. +24 °C/min
            pm_cel = min(8 * math.exp(t / 6), 800)    # dym narasta wykładniczo
            wilg_cel = max(40 - 0.3 * t, 15)
            tvoc_cel = min(60 * math.exp(t / 5), 6000)  # gazy z tlenia rosną najszybciej
            plomien = int(t > 15 and random.random() > 0.1)  # płomień migocze
        # wartości dążą do celu z bezwładnością (jak prawdziwy czujnik)
        k = 1 - math.exp(-dt / 30)
        self.temp += (temp_cel - self.temp) * (k if self.pozar_od is None else 1)
        self.pm25 += (pm_cel - self.pm25) * (k if self.pozar_od is None else 1)
        self.wilg += (wilg_cel - self.wilg) * k
        self.tvoc += (tvoc_cel - self.tvoc) * (k if self.pozar_od is None else 1)
        tvoc = max(0, round(self.tvoc + random.gauss(0, 5)))
        pm25 = max(0, round(self.pm25 + random.gauss(0, 1.5)))
        return {
            "temp_c": round(self.temp + random.gauss(0, 0.05), 2),
            "wilgotnosc_proc": round(self.wilg + random.gauss(0, 0.3), 1),
            "cisnienie_hpa": round(1013.2 + random.gauss(0, 0.1), 2),
            "pm1": round(pm25 * 0.7),
            "pm25": pm25,
            "pm10": round(pm25 * 1.3),
            "plomien": plomien,
            "ruch": int(random.random() < 0.05),
            "tvoc_ppb": tvoc,
            "eco2_ppm": 400 + round(tvoc * 0.9),  # CCS811 liczy eCO2 z TVOC, więc idą razem
            "symulacja": 1,
        }
