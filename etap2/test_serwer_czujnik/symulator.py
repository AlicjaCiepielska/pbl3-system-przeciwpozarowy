"""Udaje czujnik: wysyła pomiary na serwer bez Arduino (test serwera).

python symulator.py                 -> 1 czujnik, co 1 s, na localhost
python symulator.py 192.168.1.20 3  -> 3 czujniki na podany adres
"""
import json
import random
import sys
import time
import urllib.request

adres = sys.argv[1] if len(sys.argv) > 1 else "localhost"
ile = int(sys.argv[2]) if len(sys.argv) > 2 else 1
url = f"http://{adres}:5000/dane"

seq = 0
while True:
    seq += 1
    for n in range(1, ile + 1):
        pomiar = {"id": f"sym{n}", "seq": seq,
                  "temp": round(random.uniform(20, 26), 1), "dym": random.randint(80, 150)}
        req = urllib.request.Request(url, json.dumps(pomiar).encode(),
                                     {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=2)
            print("wysłano", pomiar)
        except OSError as e:
            print("błąd:", e)
    time.sleep(1)
