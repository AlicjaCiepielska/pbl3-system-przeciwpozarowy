#!/bin/bash
# Mesh batman-adv PBL3 - uruchamiany przy starcie przez pbl3-mesh.service
# Ustawienia w /etc/pbl3-mesh.conf: NR, BRAMKA (1 = ma Ethernet), BLOK (MAC-i do zablokowania)
source /etc/pbl3-mesh.conf
modprobe batman-adv
nmcli dev disconnect wlan0 2>/dev/null
nmcli dev set wlan0 managed no
systemctl stop wpa_supplicant
sleep 2
ip link set wlan0 down
iw dev wlan0 set type ibss
ip link set wlan0 up
iw dev wlan0 ibss join PBL3_MESH 2412 fixed-freq 02:12:34:56:78:9a
ip link add bat0 type batadv 2>/dev/null
batctl if add wlan0 || ip link set wlan0 master bat0
# diagnostyka
iw dev wlan0 info
ip -br link
batctl if
ip link set wlan0 mtu 1532 2>/dev/null || ip link set bat0 mtu 1468
ip link set bat0 up
ip addr add 10.0.0.$NR/24 dev bat0

# blokady (tylko do wymuszenia trasy przez wiele skoków)
nft delete table netdev blok 2>/dev/null
if [ -n "$BLOK" ]; then
  nft add table netdev blok
  nft add chain netdev blok wej '{ type filter hook ingress device "wlan0" priority 0; }'
  for MAC in $BLOK; do nft add rule netdev blok wej ether saddr $MAC drop; done
fi

if [ "$BRAMKA" = "1" ]; then
  # agregator: wypuszcza ruch z mesh do routera (Ethernet)
  batctl gw_mode server
  sysctl -w net.ipv4.ip_forward=1
  nft delete table ip pbl3nat 2>/dev/null
  nft add table ip pbl3nat
  nft add chain ip pbl3nat post '{ type nat hook postrouting priority 100; }'
  nft add rule ip pbl3nat post ip saddr 10.0.0.0/24 oifname "eth0" masquerade
else
  # zwykły węzeł: internet przez agregator 10.0.0.1
  batctl gw_mode client
  ip route replace default via 10.0.0.1 dev bat0
  echo "nameserver 1.1.1.1" > /etc/resolv.conf
fi
echo "Mesh PBL3 gotowy: 10.0.0.$NR"
# IPv6 (ULA): mesh fd00:10::/64, LAN fd00:77::/64
ip -6 addr add fd00:10::$NR/64 dev bat0
if [ "$BRAMKA" = "1" ]; then
  sysctl -w net.ipv6.conf.all.forwarding=1
  ip -6 addr add fd00:77::39/64 dev eth0
else
  ip -6 route replace fd00:77::/64 via fd00:10::1 dev bat0
fi
# VLAN 10 dla danych z czujników + zapora na bramce
ip link add link bat0 name bat0.10 type vlan id 10
ip addr add 10.0.10.$NR/24 dev bat0.10
ip link set bat0.10 up
if [ "$BRAMKA" = "1" ]; then
  nft -f /etc/pbl3-zapora.nft
  nft -f /etc/pbl3-zapora-vlan.nft
else
  ip rule add from 10.0.10.$NR table 10
  ip route replace default via 10.0.10.1 dev bat0.10 table 10
fi
