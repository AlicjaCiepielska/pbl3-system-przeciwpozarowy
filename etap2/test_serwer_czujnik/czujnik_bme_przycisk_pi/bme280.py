"""Minimalny sterownik BME280 / BMP280 po I2C (bez instalowania bibliotek z pip).

Wymaga smbus2 albo smbus (na Raspberry Pi OS: sudo apt install python3-smbus2).
Wzory kompensacji z noty katalogowej Bosch BME280, rozdz. 8.1 (wersja zmiennoprzecinkowa).
"""
import struct
import time

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

ID_BME280 = 0x60
ID_BMP280 = (0x56, 0x57, 0x58)


class BME280:
    def __init__(self, adres=None, magistrala=1):
        self.bus = SMBus(magistrala)
        self.adres = adres if adres is not None else self._znajdz_adres()
        chip_id = self.bus.read_byte_data(self.adres, 0xD0)
        if chip_id == ID_BME280:
            self.model = "BME280"
        elif chip_id in ID_BMP280:
            self.model = "BMP280"
        else:
            raise RuntimeError(f"Nieznany układ pod 0x{self.adres:02x} (chip id 0x{chip_id:02x})")
        self._wczytaj_kalibracje()
        if self.model == "BME280":
            self.bus.write_byte_data(self.adres, 0xF2, 0x01)  # wilgotność x1 (przed 0xF4!)
        self.bus.write_byte_data(self.adres, 0xF5, 0xA0)      # odstęp 1 s, bez filtra
        self.bus.write_byte_data(self.adres, 0xF4, 0x27)      # temp x1, ciśnienie x1, tryb ciągły
        time.sleep(0.1)

    def _znajdz_adres(self):
        for adres in (0x76, 0x77):
            try:
                self.bus.read_byte_data(adres, 0xD0)
                return adres
            except OSError:
                pass
        raise RuntimeError("Nie widzę czujnika pod 0x76 ani 0x77: sprawdź kable i czy I2C jest włączone")

    def _wczytaj_kalibracje(self):
        k = bytes(self.bus.read_i2c_block_data(self.adres, 0x88, 24))
        (self.T1, self.T2, self.T3, self.P1, self.P2, self.P3, self.P4, self.P5,
         self.P6, self.P7, self.P8, self.P9) = struct.unpack("<HhhHhhhhhhhh", k)
        if self.model == "BME280":
            self.H1 = self.bus.read_byte_data(self.adres, 0xA1)
            h = self.bus.read_i2c_block_data(self.adres, 0xE1, 7)
            self.H2 = struct.unpack("<h", bytes(h[0:2]))[0]
            self.H3 = h[2]
            self.H4 = (h[3] << 4) | (h[4] & 0x0F)
            self.H5 = (h[5] << 4) | (h[4] >> 4)
            self.H4 -= 4096 if self.H4 > 2047 else 0  # 12-bitowe liczby ze znakiem
            self.H5 -= 4096 if self.H5 > 2047 else 0
            self.H6 = struct.unpack("<b", bytes([h[6]]))[0]

    def odczyt(self):
        """Zwraca słownik: temp_c, cisnienie_hpa i (tylko BME280) wilgotnosc_proc."""
        d = self.bus.read_i2c_block_data(self.adres, 0xF7, 8)
        adc_p = (d[0] << 12) | (d[1] << 4) | (d[2] >> 4)
        adc_t = (d[3] << 12) | (d[4] << 4) | (d[5] >> 4)
        adc_h = (d[6] << 8) | d[7]
        wynik = self.kompensuj(adc_t, adc_p, adc_h if self.model == "BME280" else None)
        return wynik

    def kompensuj(self, adc_t, adc_p, adc_h=None):
        v1 = (adc_t / 16384.0 - self.T1 / 1024.0) * self.T2
        v2 = (adc_t / 131072.0 - self.T1 / 8192.0) ** 2 * self.T3
        t_fine = v1 + v2
        wynik = {"temp_c": round(t_fine / 5120.0, 2)}

        v1 = t_fine / 2.0 - 64000.0
        v2 = v1 * v1 * self.P6 / 32768.0 + v1 * self.P5 * 2.0
        v2 = v2 / 4.0 + self.P4 * 65536.0
        v1 = (self.P3 * v1 * v1 / 524288.0 + self.P2 * v1) / 524288.0
        v1 = (1.0 + v1 / 32768.0) * self.P1
        if v1:
            p = (1048576.0 - adc_p - v2 / 4096.0) * 6250.0 / v1
            p += (self.P9 * p * p / 2147483648.0 + p * self.P8 / 32768.0 + self.P7) / 16.0
            wynik["cisnienie_hpa"] = round(p / 100.0, 2)

        if adc_h is not None:
            h = t_fine - 76800.0
            h = (adc_h - (self.H4 * 64.0 + self.H5 / 16384.0 * h)) * (
                self.H2 / 65536.0 * (1.0 + self.H6 / 67108864.0 * h * (1.0 + self.H3 / 67108864.0 * h)))
            h *= 1.0 - self.H1 * h / 524288.0
            wynik["wilgotnosc_proc"] = round(min(max(h, 0.0), 100.0), 1)
        return wynik
