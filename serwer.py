# Serwer PBL3: odbiera pomiary od węzłów (HTTP na 5000, opcjonalnie mTLS na 5443)
import csv
import socket
import json
import os
import ssl
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PBL3_PORT", 5000))
KLUCZ = os.environ.get("PBL3_KLUCZ")
KATALOG = os.path.dirname(os.path.abspath(__file__))
TLS_KATALOG = os.environ.get("PBL3_TLS_KATALOG")
TLS_PORT = int(os.environ.get("PBL3_TLS_PORT", 5443))
TYLKO_TLS = os.environ.get("PBL3_TYLKO_TLS") == "1"
PRZEKAZNIKI = set(os.environ.get("PBL3_PRZEKAZNIKI", "alicja").split(","))
PLIK_CSV = os.path.join(KATALOG, "pomiary.csv")
KATALOG_ZDJEC = os.path.join(KATALOG, "zdjecia")

ostatnie = []
ostatni_seq = {}
utracone = {}
zdjecia = {}
aktywne_alarmy = {}

# fuzja czujników: ryzyko = suma wag sygnałów z jednego pomieszczenia z ostatnich 30 s
WAZNOSC_S = 30
PROG_ALARMU = 0.6
PROG_OSTRZEZENIA = 0.3
WYCISZENIE_S = 60
sygnaly = {}
historia_temp = {}
ryzyko_pomieszczen = {}
wyciszenie_do = 0.0


def ocen_pomiar(cid, dane):
    teraz = time.time()
    pom = str(dane.get("pomieszczenie") or cid)
    s = sygnaly.setdefault(pom, {})
    pm25 = dane.get("pm25")
    if isinstance(pm25, (int, float)):
        if pm25 >= 150:
            s["dym"] = (teraz, 0.5, f"gęsty dym PM2.5={pm25}")
        elif pm25 >= 55:
            s["dym"] = (teraz, 0.25, f"dym PM2.5={pm25}")
    tvoc = dane.get("tvoc_ppb")
    if isinstance(tvoc, (int, float)) and tvoc >= 2000:
        s["gazy"] = (teraz, 0.2, f"gazy TVOC={tvoc} ppb")
    if dane.get("plomien"):
        s["plomien"] = (teraz, 0.35, "czujnik płomienia")
    if dane.get("kamera_ogien"):
        s["kamera"] = (teraz, 0.35, f"kamera AI ({dane.get('pewnosc', '?')})")
    temp = dane.get("temp_c")
    if isinstance(temp, (int, float)):
        h = historia_temp.setdefault(cid, [])
        h.append((teraz, temp))
        h[:] = [(t, v) for t, v in h if teraz - t <= 90]
        wzrost = temp - min(v for t, v in h if teraz - t <= 60)
        if temp >= 57:  # czujka ciepła klasy A1
            s["temp"] = (teraz, 0.4, f"temperatura {temp} °C")
        elif wzrost >= 6:  # szybki wzrost temperatury
            s["temp"] = (teraz, 0.3, f"wzrost temp. +{wzrost:.1f} °C/min")
    swieze = {k: v for k, v in s.items() if teraz - v[0] <= WAZNOSC_S}
    sygnaly[pom] = swieze
    ryzyko = round(min(sum(w for _, w, _ in swieze.values()), 1.0), 2)
    opisy = [o for _, _, o in swieze.values()]
    ryzyko_pomieszczen[pom] = (ryzyko, opisy)
    return pom, ryzyko, opisy


def zapisz_csv(wpis):
    nowy = not os.path.exists(PLIK_CSV)
    with open(PLIK_CSV, "a", newline="") as f:
        w = csv.writer(f)
        if nowy:
            w.writerow(["czas", "id", "seq", "dane"])
        w.writerow([wpis["czas"], wpis["id"], wpis["seq"], json.dumps(wpis["dane"])])


STRONA = """<!doctype html><meta charset="utf-8"><title>PBL3 serwer</title>
<style>
body{font-family:sans-serif;margin:20px} td,th{border:1px solid #ccc;padding:4px 8px}
table{border-collapse:collapse} tr.alarm{background:#f8b4b4}
#alarm{display:none;padding:24px;margin-bottom:16px;border-radius:10px;color:#fff;font-size:28px;
  font-weight:bold;animation:mig 1s infinite}
#alarm button{font-size:18px;padding:8px 16px;margin-left:16px}
@keyframes mig{0%,100%{background:#d00}50%{background:#600}}
figure{display:inline-block;margin:0 12px 12px 0}
</style>
<div id="alarm">🔥 ALARM POŻAROWY: <span id="zrodla"></span><button onclick="potwierdz()">Potwierdź / wycisz</button></div>
<button id="dzwiek" onclick="wlaczDzwiek()">🔈 Włącz dźwięk alarmu</button>
<div id="kamery"></div>
<h2>Pomiary z czujników</h2>
<h2>Ryzyko pożaru (fuzja czujników, alarm od 0.6)</h2><p id="ryzyko">brak danych</p>
<p>Utracone pakiety (luki w seq): <span id="straty">brak</span></p>
<table><thead><tr><th>czas</th><th>czujnik</th><th>IP / kanał</th><th>seq</th><th>dane</th></tr></thead><tbody id="wiersze"></tbody></table>
<script>
let audio = null;
function wlaczDzwiek() {
  audio = new AudioContext();
  document.getElementById('dzwiek').textContent = '🔊 Dźwięk alarmu włączony';
}
function pisk() {
  if (!audio) return;
  const o = audio.createOscillator(), g = audio.createGain();
  o.frequency.value = 880; o.connect(g); g.connect(audio.destination);
  g.gain.value = 0.3; o.start(); o.stop(audio.currentTime + 0.4);
}
async function potwierdz() { await fetch('/potwierdz', {method: 'POST'}); odswiez(); }
const esc = t => String(t).replace(/[&<>]/g, z => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[z]));
async function odswiez() {
  const d = await (await fetch('/api')).json();
  const zrodla = Object.entries(d.alarmy);
  document.getElementById('alarm').style.display = zrodla.length ? 'block' : 'none';
  document.getElementById('zrodla').textContent = zrodla.map(([id, c]) => id + ' (' + c + ')').join(', ');
  if (zrodla.length) pisk();
  document.getElementById('ryzyko').innerHTML = Object.entries(d.ryzyko).map(([p, [r, o]]) =>
    `<b style="color:${r >= 0.6 ? '#d00' : r >= 0.3 ? '#c70' : '#080'}">${esc(p)}: ${r}</b>` +
    (o.length ? ' (' + esc(o.join(' + ')) + ')' : '')).join(' &nbsp;|&nbsp; ') || 'brak danych';
  document.getElementById('straty').textContent =
    Object.entries(d.utracone).map(([k, v]) => k + ': ' + v).join(', ') || 'brak';
  document.getElementById('kamery').innerHTML = Object.keys(d.kamery).length ? '<h2>Kamery</h2>' +
    Object.entries(d.kamery).map(([k, c]) =>
      `<figure><img src="/zdjecie/${esc(k)}?${esc(c)}" width="320"><figcaption>${esc(k)}, ${esc(c)}</figcaption></figure>`).join('') : '';
  document.getElementById('wiersze').innerHTML = d.ostatnie.map(w =>
    `<tr class="${w.dane.typ === 'alarm' ? 'alarm' : ''}"><td>${esc(w.czas)}</td><td>${esc(w.id)}</td>` +
    `<td>${esc(w.ip)}<br><small>${esc(w.kanal || '')}</small></td><td>${esc(w.seq)}</td><td>${esc(JSON.stringify(w.dane))}</td></tr>`).join('');
}
odswiez(); setInterval(odswiez, 1000);
</script>"""


class Obsluga(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == "/potwierdz":
            global wyciszenie_do
            print(f"[{datetime.now():%H:%M:%S}] alarm POTWIERDZONY ({', '.join(aktywne_alarmy)})")
            aktywne_alarmy.clear()
            wyciszenie_do = time.time() + WYCISZENIE_S
            self.send_response(200)
            self.end_headers()
            return
        if self.path not in ("/dane", "/zdjecie"):
            self.send_error(404)
            return
        cn = nazwa_z_certyfikatu(self.connection)
        if cn:
            # przy mTLS klucz niepotrzebny
            wezel = self.headers.get("X-Wezel-Cert") if cn in PRZEKAZNIKI else None
            self.kanal = f"TLS {wezel} → {cn}" if wezel else f"TLS {cn}"
        else:
            if TYLKO_TLS and self.client_address[0] != "127.0.0.1":
                self.send_error(403, "tylko przez TLS (port %d)" % TLS_PORT)
                return
            if KLUCZ and self.headers.get("X-Klucz") != KLUCZ:
                self.send_error(401, "zly klucz")
                return
            self.kanal = "HTTP (jawny)"
        dlugosc = int(self.headers.get("Content-Length", 0))
        if self.path == "/zdjecie":
            self.odbierz_zdjecie(dlugosc)
            return
        try:
            dane = json.loads(self.rfile.read(dlugosc))
        except json.JSONDecodeError:
            self.send_error(400, "zly JSON")
            return

        cid = str(dane.pop("id", "?"))
        seq = dane.pop("seq", None)
        if isinstance(seq, int) and cid in ostatni_seq and seq > ostatni_seq[cid] + 1:
            utracone[cid] = utracone.get(cid, 0) + seq - ostatni_seq[cid] - 1
        if isinstance(seq, int):
            ostatni_seq[cid] = seq

        wpis = {"czas": datetime.now().strftime("%H:%M:%S"), "id": cid, "seq": seq,
                "ip": self.client_address[0], "kanal": self.kanal, "dane": dane}
        ostatnie.insert(0, wpis)
        del ostatnie[50:]
        zapisz_csv(wpis)
        print(f"[{wpis['czas']}] {cid} ({wpis['ip']}, {self.kanal}) seq={seq} {dane}")
        if dane.get("typ") == "alarm":
            aktywne_alarmy.setdefault(cid, wpis["czas"])
            print("\a" + "!" * 50)
            print(f"!!! ALARM POŻAROWY od {cid} o {wpis['czas']} !!!")
            print("!" * 50)
        pom, ryzyko, opisy = ocen_pomiar(cid, dane)
        if ryzyko >= PROG_ALARMU and time.time() > wyciszenie_do and f"{pom} (fuzja)" not in aktywne_alarmy:
            aktywne_alarmy[f"{pom} (fuzja)"] = f"{wpis['czas']}: " + " + ".join(opisy)
            print("\a" + "!" * 50)
            print(f"!!! ALARM POŻAROWY w: {pom}, ryzyko {ryzyko}: {' + '.join(opisy)} !!!")
            print("!" * 50)
        elif PROG_OSTRZEZENIA <= ryzyko < PROG_ALARMU:
            print(f"    ostrzeżenie w {pom}: ryzyko {ryzyko} ({' + '.join(opisy)})")

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "alarm": bool(aktywne_alarmy), "ryzyko": ryzyko}).encode())

    def odbierz_zdjecie(self, dlugosc):
        jpeg = self.rfile.read(dlugosc)
        if not jpeg.startswith(b"\xff\xd8"):
            self.send_error(400, "to nie JPEG")
            return
        cid = "".join(z for z in self.headers.get("X-Id", "kamera") if z.isalnum() or z in "_-") or "kamera"
        teraz = datetime.now()
        zdjecia[cid] = (teraz.strftime("%H:%M:%S"), jpeg)
        os.makedirs(KATALOG_ZDJEC, exist_ok=True)
        with open(os.path.join(KATALOG_ZDJEC, f"{cid}_{teraz:%Y%m%d_%H%M%S}.jpg"), "wb") as f:
            f.write(jpeg)
        print(f"[{zdjecia[cid][0]}] zdjęcie od {cid} ({self.client_address[0]}, {self.kanal}), "
              f"{len(jpeg) // 1024} KB")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def do_GET(self):
        if self.path.startswith("/zdjecie/"):
            cid = self.path.split("/")[2].split("?")[0]
            if cid not in zdjecia:
                self.send_error(404)
                return
            tresc = zdjecia[cid][1]
            typ = "image/jpeg"
        elif self.path == "/api":
            tresc = json.dumps({"ostatnie": ostatnie, "utracone": utracone, "alarmy": aktywne_alarmy,
                                "ryzyko": ryzyko_pomieszczen,
                                "kamery": {k: c for k, (c, _) in zdjecia.items()}}).encode()
            typ = "application/json"
        else:
            tresc = STRONA.encode()
            typ = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.end_headers()
        self.wfile.write(tresc)

    def log_message(self, *args):
        pass


class SerwerTLS(ThreadingHTTPServer):
    def __init__(self, adres, obsluga, kontekst):
        super().__init__(adres, obsluga)
        self.kontekst = kontekst

    def finish_request(self, request, client_address):
        request.settimeout(10)
        try:
            tls = self.kontekst.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError) as e:
            print(f"[{datetime.now():%H:%M:%S}] ODRZUCONO połączenie TLS z {client_address[0]}: "
                  f"{getattr(e, 'reason', None) or e}")
            return
        try:
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            tls.close()


def uruchom_tls():
    from tls_pbl3 import kontekst_serwera
    k = os.path.join(KATALOG, TLS_KATALOG) if not os.path.isabs(TLS_KATALOG) else TLS_KATALOG
    ctx = kontekst_serwera(os.path.join(k, "serwer.crt"), os.path.join(k, "serwer.key"), os.path.join(k, "ca.crt"))
    serwer = SerwerTLS(("0.0.0.0", TLS_PORT), Obsluga, ctx)
    threading.Thread(target=serwer.serve_forever, daemon=True).start()
    print(f"mTLS włączone: port {TLS_PORT} (HTTPS, TLS 1.3, wymagany certyfikat klienta z {k}/ca.crt)")


def nazwa_z_certyfikatu(gniazdo):
    if not isinstance(gniazdo, ssl.SSLSocket):
        return None
    for rdn in (gniazdo.getpeercert() or {}).get("subject", ()):
        for klucz, wartosc in rdn:
            if klucz == "commonName":
                return wartosc
    return None


if __name__ == "__main__":
    print(f"Serwer działa na porcie {PORT}. Podgląd: http://localhost:{PORT}")
    print("Klucz dostępu:", "włączony" if KLUCZ else "wyłączony (ustaw PBL3_KLUCZ)")
    if TLS_KATALOG:
        uruchom_tls()
    if TYLKO_TLS:
        print(f"PBL3_TYLKO_TLS=1: port {PORT} przyjmuje pomiary tylko z 127.0.0.1, reszta tylko przez TLS")
    print("Wpisz w szkicu Arduino IP tego komputera (na Raspberry Pi: hostname -I).")
    type("Serwer6", (ThreadingHTTPServer,), {"address_family": socket.AF_INET6})(("::", PORT), Obsluga).serve_forever()
