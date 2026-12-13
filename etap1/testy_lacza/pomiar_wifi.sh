#!/bin/bash
# Pomiar WiFi w jednym punkcie: RSSI, straty i RTT (ping), przepływność (iperf3).
# Użycie na Pi:  ./pomiar_wifi.sh <IP_serwera_iperf> <srodowisko> <odleglosc_m> [przeszkody]
# Przykład:      ./pomiar_wifi.sh 192.168.77.44 budynek 10 "1 sciana"
# Na serwerze (laptop/VM w TEJ SAMEJ sieci WiFi/LAN, nie przez Tailscale):  iperf3 -s
# Wyniki dopisywane do wyniki_wifi.csv
SERWER=$1; SROD=$2; ODL=$3; PRZESZ=${4:-brak}
PLIK=wyniki_wifi.csv
[ -f $PLIK ] || echo "czas;srodowisko;odleglosc_m;przeszkody;rssi_dBm;straty_proc;rtt_sr_ms;przeplywnosc_Mbps" > $PLIK
RSSI=$(iw dev wlan0 link | awk '/signal/{print $2}')
PING=$(ping -c 100 -i 0.2 -q $SERWER)
STRATY=$(echo "$PING" | grep -oP '\d+(\.\d+)?(?=% packet loss)')
RTT=$(echo "$PING" | awk -F'/' '/rtt|round-trip/{print $5}')
MBPS=$(iperf3 -c $SERWER -t 10 -J 2>/dev/null | python3 -c "import sys,json;d=json.load(sys.stdin);print(round(d['end']['sum_received']['bits_per_second']/1e6,2))" 2>/dev/null || echo brak)
echo "$(date +%H:%M:%S);$SROD;$ODL;$PRZESZ;$RSSI;$STRATY;$RTT;$MBPS" | tee -a $PLIK
