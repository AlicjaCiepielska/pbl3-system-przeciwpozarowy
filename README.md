# PBL3: zintegrowany system przeciwpożarowy (Zespół 3)

## Struktura

- `etap1/` – sieć mesh (batman-adv), autostart mesha, testy łącza, obliczenia
- `etap2/kamera/` – ESP32-CAM (`CameraWebServer/`) i `panel_v2.py` (podgląd i analiza HSV)
- `etap2/siec/` – IPv6, NAT, VLAN i zapora (nftables)
- `etap2/test_serwer_czujnik/` – prototyp przesyłania pomiarów:
  - `serwer.py` – serwer (fuzja danych i alarm), HTTP lub mTLS
  - `agregator/` – bramka mesh: odbiera pomiary od węzłów przez mTLS i przekazuje na serwer
  - `pi_wysylacz/` – węzeł czujnikowy (`wysylacz.py`, `czujniki.py`, konfiguracje i usługi systemd dla Pi Zero W i Pi 4)
  - `tls/zrob_certyfikaty.sh`, `tls_pbl3.py` – własne CA i certyfikaty, wspólny kod TLS 1.3
  - `czujnik_bme_przycisk_pi/` – sterownik BME280 i test z przyciskiem
  - `symulator.py` – symulowany węzeł do testów

## Stan

- Pi 4 (czujniki symulowane) wysyła przez agregator z mTLS.
- Pi Zero W na razie wysyła zwykłym HTTP (`konfiguracja_pi_zero.json`); mTLS włącza się skryptem `pi_wysylacz/wlacz_tls.py`.
- Certyfikaty i klucze (`tls/certy/`) nie trafiają do repo.
