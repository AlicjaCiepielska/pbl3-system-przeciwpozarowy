import os
import time
import threading
from collections import deque

import cv2
import numpy as np
from flask import Flask, Response, jsonify

app = Flask(__name__)
URL = os.environ.get('CAMERA_URL', 'http://192.168.100.29:81/stream')
CAMERA_ID = os.environ.get('CAMERA_ID', 'camera_01')
LOWER = np.array([0, 100, 150], dtype=np.uint8)
UPPER = np.array([35, 255, 255], dtype=np.uint8)
KERNEL = np.ones((3, 3), np.uint8)
MIN_AREA = 200
CONFIRM_TIME = 1.0
MAX_GAP = 2.0
STALE_TIME = 5.0
RECONNECT_TIME = 2.0

lock = threading.Lock()
state = {'camera_id': CAMERA_ID, 'status': 'offline',
         'fire_detected': None, 'fps': 0.0, 'frames': 0}
last_frame = None
latest = None


def analyze(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, LOWER, UPPER)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, KERNEL)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL,
                                  cv2.CHAIN_APPROX_SIMPLE)
    boxes = [cv2.boundingRect(c) for c in contours
             if cv2.contourArea(c) >= MIN_AREA]
    return mask, boxes


def camera_worker():
    global last_frame, latest
    while True:
        cap = None
        times = deque(maxlen=10)
        fire_since = None
        previous_time = None
        previous_detected = None
        try:
            print('Laczenie z kamera...', flush=True)
            cap = cv2.VideoCapture(URL, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000])
            if not cap.isOpened():
                raise RuntimeError('Brak polaczenia')
            while True:
                ok, frame = cap.read()
                if not ok or frame is None:
                    raise RuntimeError('Brak nowych klatek')
                now = time.monotonic()
                mask, boxes = analyze(frame)
                candidate = bool(boxes)
                if previous_time is not None and now - previous_time > MAX_GAP:
                    fire_since = None
                    times.clear()
                previous_time = now
                if not candidate:
                    fire_since = None
                elif fire_since is None:
                    fire_since = now
                detected = fire_since is not None and now - fire_since >= CONFIRM_TIME
                times.append(now)
                fps = (len(times) - 1) / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else 0.0
                with lock:
                    last_frame = now
                    latest = (frame, mask, boxes, detected, fps)
                    state.update(status='online', fire_detected=detected,
                                 fps=round(fps, 2), frames=state['frames'] + 1)
                if previous_detected is None:
                    print('Kamera online: odbieram i analizuje obraz', flush=True)
                if detected != previous_detected:
                    print('PODEJRZENIE OGNIA' if detected else 'BRAK WYKRYCIA', flush=True)
                    previous_detected = detected
        except Exception as exc:
            print('Kamera offline:', exc, flush=True)
        finally:
            with lock:
                state.update(status='offline', fire_detected=None, fps=0.0)
                latest = None
            if cap is not None:
                cap.release()
        time.sleep(RECONNECT_TIME)


def snapshot():
    with lock:
        result = state.copy()
        data = latest
        last = last_frame
    age = None if last is None else time.monotonic() - last
    result['frame_age_s'] = None if age is None else round(age, 2)
    if age is None or age > STALE_TIME or result['status'] != 'online':
        result.update(status='offline', fire_detected=None, fps=0.0)
        data = None
    return result, data


def render(data):
    if data is None:
        image = np.zeros((480, 1280, 3), dtype=np.uint8)
        cv2.putText(image, 'BRAK POLACZENIA Z KAMERA', (100, 240),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.4, (0, 180, 255), 3)
    else:
        frame, mask, boxes, detected, fps = data
        image = frame.copy()
        for x, y, w, h in boxes:
            cv2.rectangle(image, (x, y), (x+w, y+h), (0, 0, 255), 2)
        if detected:
            label, color = 'PODEJRZENIE OGNIA', (0, 0, 255)
        elif boxes:
            label, color = 'WERYFIKACJA', (0, 200, 255)
        else:
            label, color = 'BRAK WYKRYCIA', (0, 255, 0)
        cv2.putText(image, label, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        cv2.putText(image, f'FPS: {fps:.1f}', (10, 60), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        image = np.hstack((image, cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)))
    ok, jpeg = cv2.imencode('.jpg', image)
    return jpeg.tobytes() if ok else None


def generate():
    unseen = object()
    previous = unseen
    last_sent = 0.0
    while True:
        _, data = snapshot()
        if data is not previous or (data is None and time.monotonic() - last_sent >= 1.0):
            jpeg = render(data)
            if jpeg is not None:
                previous = data
                last_sent = time.monotonic()
                yield (b'--frame\r\nContent-Type: image/jpeg\r\nContent-Length: '
                       + str(len(jpeg)).encode('ascii') + b'\r\n\r\n' + jpeg + b'\r\n')
        time.sleep(0.05)


@app.route('/')
def index():
    return '''<!doctype html>
<html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PBL3 – Detekcja ognia</title><style>
body{background:#17191e;color:#eee;font-family:Arial,sans-serif;text-align:center;padding:20px}
img{width:100%;max-width:1280px;border-radius:8px}.labels{display:flex;justify-content:space-around;max-width:1280px;margin:20px auto}
button{padding:10px 18px;margin:6px;cursor:pointer}#view[hidden]{display:none}
</style><h1>PBL3 – Detekcja ognia</h1><p>ESP32-CAM | Raspberry Pi | OpenCV</p>
<p id="status">Sprawdzanie stanu...</p>
<button id="start">Uruchom podgląd</button><button id="stop" disabled>Zatrzymaj podgląd</button>
<div id="view" hidden><div class="labels"><h2>Obraz z detekcją</h2><h2>Maska HSV</h2></div><img id="image" alt="Podgląd kamery"></div>
<script>
const start=document.getElementById('start'), stop=document.getElementById('stop'), view=document.getElementById('view'), img=document.getElementById('image'), statusEl=document.getElementById('status');
start.onclick=()=>{img.src='/video?'+Date.now();view.hidden=false;start.disabled=true;stop.disabled=false;};
stop.onclick=()=>{img.removeAttribute('src');view.hidden=true;start.disabled=false;stop.disabled=true;};
async function update(){try{const r=await fetch('/status',{cache:'no-store',signal:AbortSignal.timeout(3000)});if(!r.ok)throw Error();const s=await r.json();statusEl.textContent=(s.status==='online'?(s.fire_detected?'Podejrzenie ognia':'Brak wykrycia'):'Kamera niedostępna')+' | FPS: '+s.fps+' | Klatki: '+s.frames;}catch(e){statusEl.textContent='Brak połączenia z modułem analizy';}finally{setTimeout(update,1000);}}
update();</script></html>'''


@app.route('/video')
def video():
    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame',
                    headers={'Cache-Control': 'no-store'})


@app.route('/status')
def status():
    result, _ = snapshot()
    response = jsonify(result)
    response.headers['Cache-Control'] = 'no-store'
    return response


if __name__ == '__main__':
    threading.Thread(target=camera_worker, daemon=True).start()
    app.run(host='0.0.0.0', port=5000, threaded=True, use_reloader=False)
