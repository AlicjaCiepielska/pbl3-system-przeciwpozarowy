#!/bin/bash
# Włącza WiFi mesh (batman-adv). Użycie: sudo ./mesh_start.sh <nr>
#   1 = Pi Alicji (bramka, kabel do routera), 2 = Pi Grzesia (środek), 3 = Pi Maćka (koniec)
# Po restarcie Pi wraca do zwykłego WiFi.
NR=$1
modprobe batman-adv
nmcli dev disconnect wlan0 2>/dev/null
nmcli dev set wlan0 managed no
systemctl stop wpa_supplicant
sleep 1
ip link set wlan0 down
iw dev wlan0 set type ibss
ip link set wlan0 up
iw dev wlan0 ibss join PBL3_MESH 2412 fixed-freq 02:12:34:56:78:9a
batctl if add wlan0
ip link set wlan0 mtu 1532 2>/dev/null || ip link set bat0 mtu 1468
ip link set bat0 up
ip addr add 10.0.0.$NR/24 dev bat0
echo "MAC wlan0: $(cat /sys/class/net/wlan0/address)"
echo "Mesh gotowy, adres 10.0.0.$NR"
