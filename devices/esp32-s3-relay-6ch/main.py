import time
time.sleep(2) 
import network, os, machine, gc
import urequests as requests
import json

# โหลด Config
try:
    with open('config.json', 'r') as f:
        config = json.load(f)
except OSError:
    print("Config not found! Please upload config.json")
    time.sleep(5)
    machine.reset()

def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print('Connecting to WiFi...')
        wlan.connect(config['wifi_ssid'], config['wifi_password'])
        for _ in range(20):
            if wlan.isconnected():
                break
            time.sleep(0.5)
    print('WiFi Connected:', wlan.ifconfig()[0])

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
connect_wifi()
gc.collect()
check_ota()

print("Starting Application...")
try:
    import app
except Exception as e:
    print("App crashed:", e)
    time.sleep(5)
    machine.reset()
