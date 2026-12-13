"""Minimalny serwer testowy PBL3: odbiera pomiary od czujników po HTTP.

Uruchomienie:  python serwer.py          (tylko biblioteka standardowa, nic nie trzeba instalować)
Podgląd:       http://localhost:5000     (tabela odświeża się co 2 s)
Wysyłka:       POST http://<IP_Pi>:5000/dane  z JSON-em, np.
               {"id": "czujnik1", "seq": 7, "pomieszczenie": "kuchnia", "temp_c": 23.4, "pm25": 12, "plomien": 0}
               Odpowiedź: {"ok": true, "alarm": false, "ryzyko": 0.0}  (węzeł steruje wg niej buzzerem)
Alarm:         wystawia SERWER z fuzji czujników w pomieszczeniu (dym PM2.5 + płomień + temperatura),
               patrz ocen_pomiar(); "typ": "alarm" (przycisk) = alarm ręczny od razu
Klucz:         gdy serwer jest dostępny z internetu, ustaw zmienną PBL3_KLUCZ, np.
               PBL3_KLUCZ=ZMIEN_MNIE python3 serwer.py
               wtedy przyjmowane są tylko zapytania z nagłówkiem  X-Klucz: ZMIEN_MNIE
"""
import csv
import socket
import json
import os
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PBL3_PORT", 5000))
KLUCZ = os.environ.get("PBL3_KLUCZ")
KATALOG = os.path.dirname(os.path.abspath(__file__))
PLIK_CSV = os.path.join(KATALOG, "pomiary.csv")

ostatnie = []      # ostatnie 50 pomiarów do podglądu
ostatni_seq = {}   # id czujnika -> ostatni numer sekwencyjny
utracone = {}      # id czujnika -> liczba brakujących numerów

aktywne_alarmy = {}  # id źródła -> czas pierwszego alarmu; trwa aż ktoś potwierdzi na stronie

# ---- Fuzja czujników: alarm wystawia serwer (węzeł centralny) ----
# Każdy węzeł podaje "pomieszczenie"; serwer łączy świeże (do WAZNOSC_S) sygnały z jednego pomieszczenia.
# Ryzyko = suma wag sygnałów, które przekroczyły próg. ALARM gdy ryzyko >= PROG_ALARMU,
# czyli muszą się zgodzić co najmniej dwa różne zjawiska (np. dym + płomień, płomień + szybki wzrost temp.).
WAZNOSC_S = 30
PROG_ALARMU = 0.6
PROG_OSTRZEZENIA = 0.3
WYCISZENIE_S = 60            # po "Potwierdź" fuzja nie podnosi alarmu ponownie przez 60 s
sygnaly = {}                 # pomieszczenie -> {nazwa sygnału: (czas, waga, opis)}
historia_temp = {}           # id węzła -> [(czas, temp)] z ostatnich 90 s (szybkość wzrostu)
ryzyko_pomieszczen = {}      # pomieszczenie -> (ryzyko, lista opisów) do podglądu
wyciszenie_do = 0.0


def ocen_pomiar(cid, dane):
    """Zamienia jeden pomiar na sygnały pożarowe i zwraca (pomieszczenie, ryzyko, opisy)."""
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
    if isinstance(tvoc, (int, float)) and tvoc >= 2000:  # CCS811: dużo lotnych gazów (tlenie, dym)
        s["gazy"] = (teraz, 0.2, f"gazy TVOC={tvoc} ppb")
    if dane.get("plomien"):
        s["plomien"] = (teraz, 0.35, "czujnik płomienia")
    temp = dane.get("temp_c")
    if isinstance(temp, (int, float)):
        h = historia_temp.setdefault(cid, [])
        h.append((teraz, temp))
        h[:] = [(t, v) for t, v in h if teraz - t <= 90]
        wzrost = temp - min(v for t, v in h if teraz - t <= 60)
        if temp >= 57:  # próg czujki ciepła klasy A1 (PN-EN 54-5: 54-65 °C)
            s["temp"] = (teraz, 0.4, f"temperatura {temp} °C")
        elif wzrost >= 6:  # czujka różniczkowa: szybki wzrost temperatury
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
</style>
<div id="alarm">🔥 ALARM POŻAROWY: <span id="zrodla"></span><button onclick="potwierdz()">Potwierdź / wycisz</button></div>
<button id="dzwiek" onclick="wlaczDzwiek()">🔈 Włącz dźwięk alarmu</button>
<h2>Pomiary z czujników</h2>
<h2>Ryzyko pożaru (fuzja czujników, alarm od 0.6)</h2><p id="ryzyko">brak danych</p>
<p>Utracone pakiety (luki w seq): <span id="straty">brak</span></p>
<table><thead><tr><th>czas</th><th>czujnik</th><th>IP / kanał</th><th>seq</th><th>dane</th></tr></thead><tbody id="wiersze"></tbody></table>
<script>
let audio = null;
function wlaczDzwiek() {  // przeglądarka pozwala grać dźwięk dopiero po kliknięciu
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
  document.getElementById('wiersze').innerHTML = d.ostatnie.map(w =>
    `<tr class="${w.dane.typ === 'alarm' ? 'alarm' : ''}"><td>${esc(w.czas)}</td><td>${esc(w.id)}</td>` +
    `<td>${esc(w.ip)}<br><small>${esc(w.kanal || '')}</small></td><td>${esc(w.seq)}</td><td>${esc(JSON.stringify(w.dane))}</td></tr>`).join('');
}
odswiez(); setInterval(odswiez, 1000);
</script>"""


class Obsluga(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == "/potwierdz":
            # potwierdzenie z przycisku na stronie (bez klucza, żeby działało z przeglądarki)
            global wyciszenie_do
            print(f"[{datetime.now():%H:%M:%S}] alarm POTWIERDZONY ({', '.join(aktywne_alarmy)})")
            aktywne_alarmy.clear()
            wyciszenie_do = time.time() + WYCISZENIE_S
            self.send_response(200)
            self.end_headers()
            return
        if self.path != "/dane":
            self.send_error(404)
            return
        if KLUCZ and self.headers.get("X-Klucz") != KLUCZ:
            self.send_error(401, "zly klucz")
            return
        self.kanal = "HTTP"
        dlugosc = int(self.headers.get("Content-Length", 0))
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
            print("\a" + "!" * 50)  # \a = sygnał dźwiękowy terminala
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

        # odpowiedź mówi węzłowi, czy w budynku jest alarm (węzeł włącza wtedy buzzer)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "alarm": bool(aktywne_alarmy), "ryzyko": ryzyko}).encode())

    def do_GET(self):
        if self.path == "/api":
            tresc = json.dumps({"ostatnie": ostatnie, "utracone": utracone, "alarmy": aktywne_alarmy,
                                "ryzyko": ryzyko_pomieszczen}).encode()
            typ = "application/json"
        else:
            tresc = STRONA.encode()
            typ = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", typ)
        self.end_headers()
        self.wfile.write(tresc)

    def log_message(self, *args):
        pass  # wyłącza domyślny log każdego zapytania, wypisujemy własny


if __name__ == "__main__":
    print(f"Serwer działa na porcie {PORT}. Podgląd: http://localhost:{PORT}")
    print("Klucz dostępu:", "włączony" if KLUCZ else "wyłączony (ustaw PBL3_KLUCZ)")
    print("Wpisz w szkicu Arduino IP tego komputera (na Raspberry Pi: hostname -I).")
    type("Serwer6", (ThreadingHTTPServer,), {"address_family": socket.AF_INET6})(("::", PORT), Obsluga).serve_forever()
