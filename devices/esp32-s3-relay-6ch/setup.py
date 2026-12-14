# setup.py - WiFi / MQTT provisioning portal for ESP32-S3 Relay 6CH
#
# Starts an access point with a captive portal, lets you edit config.json
# from a phone, then reboots. Updated over USB only (OTA ships app.py only).

import time
import json
import os
import socket
import select
import binascii
import network
import machine
from machine import Pin
import status_led as led

AP_IP = '192.168.4.1'
DEFAULT_AP_PASSWORD = 'cosymate123'      # change it from the portal page
PORTAL_TIMEOUT_S = 300                   # reboot after 5 min without any request
DEFAULT_OTA_URL = 'https://api.github.com/repos/narin057/cosymate-iot-firmware/releases/latest'
BUZZER_PIN = 21                          # GP21, assumed ACTIVE buzzer

SECRET_FIELDS = ('wifi_password', 'mqtt_pass', 'ap_password')

DEFAULTS = {
    'mqtt_port': 8883,
    'client_id': 'esp32relay01',
    'topic_cmd': 'home/relay01/cmd',
    'topic_state': 'home/relay01/state',
    'use_tls': True,
}

try:
    _buzzer = Pin(BUZZER_PIN, Pin.OUT, value=0)
except Exception:
    _buzzer = None


def log(msg):
    print('[SETUP] ' + msg)


def beep(count=1, ms=120):
    if not _buzzer:
        return
    for _ in range(count):
        _buzzer.value(1)
        time.sleep_ms(ms)
        _buzzer.value(0)
        time.sleep_ms(ms)


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def url_decode(s):
    s = s.replace('+', ' ')
    parts = s.split('%')
    out = bytearray(parts[0].encode())
    for p in parts[1:]:
        try:
            out.append(int(p[:2], 16))
            out.extend(p[2:].encode())
        except ValueError:
            out.extend(b'%' + p.encode())
    try:
        return out.decode()
    except Exception:
        return ''


def parse_form(body):
    data = {}
    try:
        text = body.decode()
    except Exception:
        return data
    for pair in text.split('&'):
        if '=' in pair:
            k, v = pair.split('=', 1)
            data[url_decode(k)] = url_decode(v)
    return data


def fw_version():
    try:
        with open('version.json') as f:
            return json.load(f)['version']
    except Exception:
        return 'unknown'


def scan_networks():
    ssids = []
    try:
        sta = network.WLAN(network.STA_IF)
        sta.active(True)
        try:
            sta.disconnect()
        except Exception:
            pass
        time.sleep_ms(300)
        found = sta.scan()
        found.sort(key=lambda n: n[3], reverse=True)
        for n in found:
            try:
                name = n[0].decode()
            except Exception:
                continue
            if name and name not in ssids:
                ssids.append(name)
            if len(ssids) >= 15:
                break
    except Exception as e:
        log('Scan failed: %s' % e)
    return ssids


# ------------------------------------------------------------
# Config validation / saving
# ------------------------------------------------------------

def build_config(form, old):
    def g(k):
        return form.get(k, '').strip()

    ssid = g('wifi_ssid')
    if not ssid:
        return None, 'WiFi name is required.'

    broker = g('mqtt_broker')
    if not broker:
        return None, 'MQTT broker is required.'

    try:
        port = int(g('mqtt_port'))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        return None, 'MQTT port must be a number between 1 and 65535.'

    client_id = g('client_id')
    topic_cmd = g('topic_cmd')
    topic_state = g('topic_state')
    if not client_id or not topic_cmd or not topic_state:
        return None, 'Client ID and both topics are required.'
    if topic_cmd == topic_state:
        return None, 'Command and state topics must be different.'

    # WiFi password: blank keeps the current one only for the same network
    wifi_pw = form.get('wifi_password', '')
    if wifi_pw:
        if not 8 <= len(wifi_pw) <= 63:
            return None, 'WiFi password must be 8-63 characters.'
    elif ssid == old.get('wifi_ssid'):
        wifi_pw = old.get('wifi_password', '')

    mqtt_user = g('mqtt_user')
    mqtt_pass = form.get('mqtt_pass', '')
    if not mqtt_user:
        mqtt_pass = ''
    elif not mqtt_pass:
        mqtt_pass = old.get('mqtt_pass', '')

    ap_pw = form.get('ap_password', '')
    if ap_pw:
        if not 8 <= len(ap_pw) <= 63:
            return None, 'Setup password must be 8-63 characters.'
    else:
        ap_pw = old.get('ap_password', '')

    new = dict(old)
    new['wifi_ssid'] = ssid
    new['wifi_password'] = wifi_pw
    new['mqtt_broker'] = broker
    new['mqtt_port'] = port
    new['mqtt_user'] = mqtt_user
    new['mqtt_pass'] = mqtt_pass
    new['client_id'] = client_id
    new['topic_cmd'] = topic_cmd
    new['topic_state'] = topic_state
    new['use_tls'] = 'use_tls' in form
    if ap_pw:
        new['ap_password'] = ap_pw
    if not new.get('ota_url'):
        new['ota_url'] = DEFAULT_OTA_URL
    return new, None


def save_config(cfg):
    with open('config.json.tmp', 'w') as f:
        json.dump(cfg, f)
    try:
        os.remove('config.json')
    except OSError:
        pass
    os.rename('config.json.tmp', 'config.json')


# ------------------------------------------------------------
# Web pages
# ------------------------------------------------------------

CSS = (
    '<style>'
    'body{font-family:sans-serif;background:#f4f5f7;margin:0;padding:16px;color:#222}'
    'form,.box{max-width:460px;margin:auto}'
    'h1{font-size:22px;margin:0 0 12px}'
    'h2{font-size:16px;margin:22px 0 2px;color:#0d74ce}'
    'label{display:block;font-size:13px;margin-top:10px}'
    'input{width:100%;box-sizing:border-box;padding:10px;margin-top:4px;'
    'font-size:16px;border:1px solid #ccc;border-radius:6px}'
    '.chk input{width:auto;margin-right:8px}'
    'button{width:100%;margin-top:22px;padding:12px;font-size:16px;'
    'background:#0d74ce;color:#fff;border:0;border-radius:6px}'
    '.err{background:#fde8e8;color:#b00020;padding:10px;border-radius:6px}'
    '.ok{background:#e6f4ea;color:#1b6e2d;padding:10px;border-radius:6px}'
    'small{color:#777}'
    '</style>'
)

HEAD = ('<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Relay Setup</title>' + CSS + '</head><body>')


def page(cfg, ssids, msg=''):
    c = dict(DEFAULTS)
    c.update(cfg)

    def val(k):
        return esc(c.get(k, ''))

    def inp(label, name, typ='text', value=None, ph='', extra=''):
        v = val(name) if value is None else esc(value)
        return ('<label>%s<input name="%s" type="%s" value="%s" '
                'placeholder="%s" %s></label>' % (label, name, typ, v, esc(ph), extra))

    h = HEAD + '<form method="POST" action="/save"><h1>Relay Setup</h1>'
    if msg:
        h += '<p class="err">%s</p>' % esc(msg)

    h += '<h2>WiFi</h2>'
    h += ('<label>WiFi name<input name="wifi_ssid" list="nets" value="%s" '
          'maxlength="32" required></label>' % val('wifi_ssid'))
    h += '<datalist id="nets">%s</datalist>' % ''.join(
        '<option value="%s">' % esc(s) for s in ssids)
    h += inp('WiFi password', 'wifi_password', 'password', '',
             '(unchanged)' if c.get('wifi_password') else '')

    h += '<h2>MQTT</h2>'
    h += inp('Broker', 'mqtt_broker', extra='required')
    h += inp('Port', 'mqtt_port', 'number', extra='min="1" max="65535" required')
    h += inp('Username', 'mqtt_user')
    h += inp('Password', 'mqtt_pass', 'password', '',
             '(unchanged)' if c.get('mqtt_pass') else '')
    h += ('<label class="chk"><input type="checkbox" name="use_tls" %s>'
          'Use TLS <small>(needs ca.pem on the board)</small></label>'
          % ('checked' if c.get('use_tls') else ''))

    h += '<h2>Device</h2>'
    h += inp('Client ID', 'client_id', extra='required')
    h += inp('Command topic', 'topic_cmd', extra='required')
    h += inp('State topic', 'topic_state', extra='required')

    h += '<h2>Setup access point</h2>'
    h += inp('Setup password (8+ chars)', 'ap_password', 'password', '',
             '(unchanged)' if c.get('ap_password') else 'default password in use')

    h += '<button type="submit">Save and reboot</button>'
    h += '<p><small>Firmware %s. Blank password fields keep the current value.</small></p>' % esc(fw_version())
    h += '</form></body></html>'
    return h


def done_page():
    return (HEAD + '<div class="box"><h1>Relay Setup</h1>'
            '<p class="ok">Saved. The board is rebooting and will join your WiFi.</p>'
            '<p>Reconnect your phone to your normal WiFi network.</p></div></body></html>')


# ------------------------------------------------------------
# HTTP + DNS handling
# ------------------------------------------------------------

def send(conn, body, status='200 OK', ctype='text/html; charset=utf-8'):
    data = body.encode() if isinstance(body, str) else body
    hdr = ('HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n'
           'Cache-Control: no-store\r\nConnection: close\r\n\r\n'
           % (status, ctype, len(data)))
    conn.sendall(hdr.encode())
    conn.sendall(data)


def handle_http(srv, old, ssids):
    conn, addr = srv.accept()
    saved = False
    try:
        conn.settimeout(3)
        req = b''
        while b'\r\n\r\n' not in req and len(req) < 4096:
            chunk = conn.recv(512)
            if not chunk:
                break
            req += chunk

        head, _, body = req.partition(b'\r\n\r\n')
        lines = head.decode().split('\r\n')
        parts = lines[0].split(' ')
        method = parts[0]
        path = parts[1] if len(parts) > 1 else '/'

        length = 0
        for line in lines[1:]:
            if line.lower().startswith('content-length:'):
                length = int(line.split(':', 1)[1].strip())
        while len(body) < length and len(body) < 4096:
            chunk = conn.recv(512)
            if not chunk:
                break
            body += chunk

        if path.startswith('/favicon'):
            send(conn, 'Not found', '404 Not Found', 'text/plain')

        elif method == 'POST' and path.startswith('/save'):
            form = parse_form(body)
            new, err = build_config(form, old)
            if err:
                log('Rejected: ' + err)
                beep(1, 400)
                show = dict(old)
                for k in form:
                    if k not in SECRET_FIELDS:
                        show[k] = form[k]
                show['use_tls'] = 'use_tls' in form
                send(conn, page(show, ssids, err))
            else:
                save_config(new)
                log('Config saved')
                send(conn, done_page())
                saved = True

        else:
            send(conn, page(old, ssids))

    except Exception as e:
        log('HTTP error: %s' % e)
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return saved


_IP_BYTES = bytes(int(x) for x in AP_IP.split('.'))


def dns_reply(q):
    i = 12
    while q[i] != 0:
        i += q[i] + 1
    i += 5                                  # null byte + QTYPE + QCLASS
    qtype = q[i - 4:i - 2]
    head = q[:2] + b'\x81\x80' + b'\x00\x01'
    if qtype == b'\x00\x01':                # A record -> point to us
        return (head + b'\x00\x01\x00\x00\x00\x00' + q[12:i] +
                b'\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04' + _IP_BYTES)
    return head + b'\x00\x00\x00\x00\x00\x00' + q[12:i]   # empty answer


def handle_dns(sock):
    try:
        data, addr = sock.recvfrom(512)
        sock.sendto(dns_reply(data), addr)
    except Exception:
        pass


# ------------------------------------------------------------
# Portal entry point
# ------------------------------------------------------------

def run(cfg=None, timeout_s=PORTAL_TIMEOUT_S, quiet=False):
    cfg = cfg or {}
    led.solid(led.PURPLE)
    log('Scanning WiFi networks')
    ssids = scan_networks()

    mac = binascii.hexlify(network.WLAN(network.STA_IF).config('mac')[-2:]).decode().upper()
    ap_ssid = 'Relay-Setup-' + mac
    ap_pw = cfg.get('ap_password') or DEFAULT_AP_PASSWORD
    if len(ap_pw) < 8:
        ap_pw = DEFAULT_AP_PASSWORD

    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid=ap_ssid, password=ap_pw, authmode=network.AUTH_WPA2_PSK)
    ap.ifconfig((AP_IP, '255.255.255.0', AP_IP, AP_IP))
    log('Access point: %s  (http://%s)' % (ap_ssid, AP_IP))

    http = socket.socket()
    http.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    http.bind(('0.0.0.0', 80))
    http.listen(2)

    dns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dns.bind(('0.0.0.0', 53))

    poller = select.poll()
    poller.register(http, select.POLLIN)
    poller.register(dns, select.POLLIN)

    if not quiet:
        beep(1, 200)

    deadline = time.ticks_add(time.ticks_ms(), timeout_s * 1000)
    last_blink = time.ticks_ms()
    led_on = True
    saved = False

    while time.ticks_diff(deadline, time.ticks_ms()) > 0:

        for sock, ev in poller.poll(500):
            if sock is http:
                deadline = time.ticks_add(time.ticks_ms(), timeout_s * 1000)
                if handle_http(http, cfg, ssids):
                    saved = True
            elif sock is dns:
                handle_dns(dns)

        if saved:
            break

        now = time.ticks_ms()
        if time.ticks_diff(now, last_blink) > 500:      # slow purple blink
            last_blink = now
            led_on = not led_on
            if led_on:
                led.solid(led.PURPLE)
            else:
                led.off()

    for s in (http, dns):
        try:
            s.close()
        except Exception:
            pass
    ap.active(False)

    if saved:
        led.solid(led.GREEN)
        beep(2, 120)
        time.sleep(1.5)
    else:
        log('Timeout - rebooting')
    machine.reset()
