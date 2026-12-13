#!/bin/sh
# Scenariusz pożaru dla symulowanych czujników na Pi 4 (wysylacz.py z konfiguracja_pi4.json).
#   sh pozar.sh start   -> dym, temperatura i płomień zaczynają rosnąć (alarm na serwerze po ok. 15-20 s)
#   sh pozar.sh stop    -> koniec pożaru, wartości wracają do normy
PLIK=/tmp/pbl3_pozar
case "$1" in
  start) touch "$PLIK"; echo "Pożar symulowany: START" ;;
  stop)  rm -f "$PLIK"; echo "Pożar symulowany: STOP" ;;
  *)     echo "użycie: sh pozar.sh start|stop" ;;
esac
