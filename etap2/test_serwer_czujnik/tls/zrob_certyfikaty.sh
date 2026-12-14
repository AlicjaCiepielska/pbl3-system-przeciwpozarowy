#!/usr/bin/env bash
# Tworzy CA projektu i certyfikaty urządzeń (mTLS). Uruchomić raz na serwerze.
# Nowy węzeł: bash zrob_certyfikaty.sh nowy-wezel
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p certy
cd certy
umask 077

if [ ! -f ca.key ]; then
  openssl ecparam -name prime256v1 -genkey -noout -out ca.key
  openssl req -x509 -new -key ca.key -sha256 -days 3650 -subj "/O=PBL3 Grupa 4/CN=PBL3 CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" -out ca.crt
  echo "utworzono CA: certy/ca.crt"
fi

zrob() {
  local n=$1 eku=$2
  if [ -f "$n.crt" ]; then echo "$n.crt już jest, pomijam (usuń go, żeby zrobić nowy)"; return; fi
  openssl ecparam -name prime256v1 -genkey -noout -out "$n.key"
  openssl req -new -key "$n.key" -subj "/O=PBL3 Grupa 4/CN=$n" -out "$n.csr"
  printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=%s\nsubjectAltName=DNS:%s\n' \
    "$eku" "$n" > "$n.ext"
  openssl x509 -req -in "$n.csr" -CA ca.crt -CAkey ca.key -CAcreateserial -days 825 -sha256 \
    -extfile "$n.ext" -out "$n.crt" 2>/dev/null
  rm -f "$n.csr" "$n.ext"
  echo "utworzono certy/$n.crt + $n.key ($eku)"
}

if [ $# -gt 0 ]; then
  for n in "$@"; do zrob "$n" clientAuth; done
else
  zrob serwer   serverAuth
  zrob alicja   serverAuth,clientAuth
  zrob pi-macka clientAuth
  zrob pizero   clientAuth
fi
chmod 644 ./*.crt
echo
echo "Sprawdzenie:"; for c in *.crt; do [ "$c" = ca.crt ] || openssl verify -CAfile ca.crt "$c"; done
