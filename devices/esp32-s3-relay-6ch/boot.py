# boot.py
import network
import webrepl
import time
import json
import gc

print("Booting system...")

# 1. โหลด Config เพื่อเอา SSID/Password
try:
    with open('config.json', 'r') as f:
        config = json.load(f)
        
    # 2. เชื่อมต่อ WiFi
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
    
except Exception as e:
    print("Boot Config Error:", e)

# 3. เปิดใช้งาน WebREPL
try:
    webrepl.start()
    print("WebREPL Started")
except Exception as e:
    print("WebREPL Error:", e)

# 4. ล้าง Memory
gc.collect()
print("Boot sequence complete.")
