# Wspólne funkcje mTLS (TLS 1.3 + certyfikaty z naszego CA)
import http.client
import ssl
from urllib.parse import urlsplit


def _kontekst(strona, cert, klucz, ca):
    ctx = ssl.SSLContext(strona)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert, klucz)
    ctx.load_verify_locations(ca)  # tylko nasze CA
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def kontekst_serwera(cert, klucz, ca):
    return _kontekst(ssl.PROTOCOL_TLS_SERVER, cert, klucz, ca)


def kontekst_klienta(cert, klucz, ca):
    ctx = _kontekst(ssl.PROTOCOL_TLS_CLIENT, cert, klucz, ca)
    ctx.check_hostname = True
    return ctx


def nazwa_z_certyfikatu(gniazdo):
    if not isinstance(gniazdo, ssl.SSLSocket):
        return None
    cert = gniazdo.getpeercert() or {}
    for rdn in cert.get("subject", ()):
        for klucz, wartosc in rdn:
            if klucz == "commonName":
                return wartosc
    return None


class _PolaczenieTLS(http.client.HTTPSConnection):
    # sprawdzamy nazwę z certyfikatu, a nie IP
    def __init__(self, host, port, nazwa, kontekst, timeout):
        super().__init__(host, port, context=kontekst, timeout=timeout)
        self._nazwa = nazwa

    def connect(self):
        http.client.HTTPConnection.connect(self)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self._nazwa)


def wyslij(url, tresc, naglowki, kontekst, nazwa_serwera=None, timeout=5):
    # każdy błąd jako OSError, żeby wysylacz zbuforował pomiar
    u = urlsplit(url)
    sciezka = u.path or "/"
    if u.query:
        sciezka += "?" + u.query
    polaczenie = _PolaczenieTLS(u.hostname, u.port or 443, nazwa_serwera or u.hostname, kontekst, timeout)
    try:
        polaczenie.request("POST", sciezka, tresc, naglowki)
        odp = polaczenie.getresponse()
        dane = odp.read()
    except http.client.HTTPException as e:
        raise OSError(f"błąd HTTP: {e!r}") from e
    finally:
        polaczenie.close()
    if odp.status >= 400:
        raise OSError(f"serwer odpowiedział {odp.status}: {dane[:100]!r}")
    return odp.status, dane
