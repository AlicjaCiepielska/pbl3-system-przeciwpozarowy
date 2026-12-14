# Agregator na Pi Alicji: odbiera pomiary od węzłów (mTLS) i przekazuje na serwer (mTLS)
import json
import os
import ssl
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KATALOG = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(KATALOG, ".."))
import tls_pbl3  # noqa: E402

PLIK_KONF = os.path.join(KATALOG, sys.argv[1] if len(sys.argv) > 1 else "konfiguracja_agregator.json")
with open(PLIK_KONF) as f:
    KONF = json.load(f)


def sciezka(p):
    return p if os.path.isabs(p) else os.path.join(KATALOG, p)


CTX_WEZLY = tls_pbl3.kontekst_serwera(sciezka(KONF["tls_cert"]), sciezka(KONF["tls_klucz"]), sciezka(KONF["tls_ca"]))
CTX_SERWER = tls_pbl3.kontekst_klienta(sciezka(KONF["tls_cert"]), sciezka(KONF["tls_klucz"]), sciezka(KONF["tls_ca"]))
licznik = {"przekazane": 0, "bledy": 0}


class Obsluga(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path not in ("/dane", "/zdjecie"):
            self.send_error(404)
            return
        wezel = tls_pbl3.nazwa_z_certyfikatu(self.connection)
        tresc = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        naglowki = {"Content-Type": self.headers.get("Content-Type", "application/json"),
                    "X-Wezel-Cert": wezel}
        if self.headers.get("X-Id"):
            naglowki["X-Id"] = self.headers["X-Id"]
        teraz = f"{datetime.now():%H:%M:%S}"
        try:
            kod, odp = tls_pbl3.wyslij(KONF["serwer"] + self.path, tresc, naglowki, CTX_SERWER,
                                       KONF.get("tls_nazwa_serwera", "serwer"), timeout=5)
        except OSError as e:
            licznik["bledy"] += 1
            print(f"[{teraz}] {wezel}: serwer niedostępny ({e}), węzeł zbuforuje pomiar")
            self.send_error(502, "serwer niedostepny")
            return
        licznik["przekazane"] += 1
        print(f"[{teraz}] {wezel} ({self.client_address[0]}) {self.path} {len(tresc)} B -> serwer OK "
              f"(razem {licznik['przekazane']}, błędów {licznik['bledy']})")
        self.send_response(kod)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(odp)))
        self.end_headers()
        self.wfile.write(odp)

    def log_message(self, *args):
        pass


class SerwerTLS(ThreadingHTTPServer):
    def finish_request(self, request, client_address):
        request.settimeout(10)
        try:
            tls = CTX_WEZLY.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError) as e:
            print(f"[{datetime.now():%H:%M:%S}] ODRZUCONO połączenie z {client_address[0]}: "
                  f"{getattr(e, 'reason', None) or e}")
            return
        try:
            Obsluga(tls, client_address, self)
        finally:
            tls.close()


if __name__ == "__main__":
    port = KONF.get("port", 5443)
    print(f"Agregator (Pi Alicji): nasłuch mTLS na porcie {port}, przekazuję na {KONF['serwer']} "
          f"(certyfikat serwera: {KONF.get('tls_nazwa_serwera', 'serwer')})")
    SerwerTLS(("0.0.0.0", port), Obsluga).serve_forever()
