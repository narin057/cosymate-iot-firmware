import time
time.sleep(2)
import network, os, machine, gc
import urequests as requests
import json

SETUP_FLAG = 'setup.flag'
WIFI_TIMEOUT_S = 30


def file_exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def load_config():
    try:
        with open('config.json', 'r') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def config_ok(cfg):
    return bool(cfg.get('wifi_ssid') and cfg.get('mqtt_broker'))


def run_setup(cfg, quiet=False):
    try:
        import setup
    except ImportError:
        print("setup.py missing! Upload setup.py to the board")
        time.sleep(5)
        machine.reset()
    setup.run(cfg, quiet=quiet)
    machine.reset()


def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print('Connecting to WiFi...')
        wlan.connect(config['wifi_ssid'], config.get('wifi_password', ''))
        for _ in range(WIFI_TIMEOUT_S * 2):
            if wlan.isconnected():
                break
            time.sleep(0.5)
    if wlan.isconnected():
        print('WiFi Connected:', wlan.ifconfig()[0])
        return True
    print('WiFi connection failed')
    return False


def check_ota():
    try:
        print("Checking OTA...")
        headers = {"User-Agent": "ESP32-OTA"}
        res = requests.get(config['ota_url'], headers=headers)

        if res.status_code == 200:
            data = res.json()
            latest_version = data['tag_name']

            with open('version.json', 'r') as f:
                current_version = json.load(f)['version']

            if latest_version != current_version:
                print(f"Update found: {current_version} -> {latest_version}")
                for asset in data['assets']:
                    if asset['name'] == 'app.py':
                        download_url = asset['browser_download_url']
                        update_firmware(download_url, latest_version)
                        return
            else:
                print("Firmware up to date.")
        else:
            print("Failed to check OTA, HTTP:", res.status_code)
        res.close()
    except Exception as e:
        print("OTA Error:", e)


def update_firmware(url, new_version):
    print("Downloading...")
    try:
        res = requests.get(url)
        with open('app.py.new', 'wb') as f:
            f.write(res.content)
        res.close()

        if 'app.py' in os.listdir():
            os.remove('app.py')
        os.rename('app.py.new', 'app.py')

        with open('version.json', 'w') as f:
            json.dump({"version": new_version}, f)

        print("Update OK! Rebooting...")
        time.sleep(2)
        machine.reset()
    except Exception as e:
        print("Download failed:", e)
        if 'app.py.new' in os.listdir():
            os.remove('app.py.new')


# ----- Main Execution -----
config = load_config()

# 1) Setup requested (BOOT button held in app.py)
if file_exists(SETUP_FLAG):
    try:
        os.remove(SETUP_FLAG)
    except OSError:
        pass
    print("Setup mode requested")
    run_setup(config)

# 2) No usable config
if not config_ok(config):
    print("Config missing or incomplete - starting setup portal")
    run_setup(config)

# 3) WiFi does not connect (wrong password, router gone...)
if not connect_wifi():
    print("Starting setup portal (reboots and retries after timeout)")
    run_setup(config, quiet=True)

gc.collect()
check_ota()

print("Starting Application...")
try:
    import app
except Exception as e:
    print("App crashed:", e)
    time.sleep(5)
    machine.reset()
