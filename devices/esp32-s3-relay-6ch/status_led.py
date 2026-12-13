
from machine import Pin
from neopixel import NeoPixel
import time

# Waveshare ESP32-S3-Relay-6CH
LED_PIN = 38
LED_COUNT = 1

# Brightness limit
BRIGHTNESS = 40

rgb = NeoPixel(Pin(LED_PIN), LED_COUNT)

def set_color(r, g, b):
    # Limit brightness
    r = int(r * BRIGHTNESS / 255)
    g = int(g * BRIGHTNESS / 255)
    b = int(b * BRIGHTNESS / 255)

    rgb[0] = (r, g, b)
    rgb.write()

def off():
    set_color(0, 0, 0)

def solid(color):
    set_color(*color)

def blink(color, count=3, interval=0.3):
    for _ in range(count):
        solid(color)
        time.sleep(interval)
        off()
        time.sleep(interval)

# Standard status colors
BLUE   = (0, 0, 255)
GREEN  = (0, 255, 0)
YELLOW = (255, 150, 0)
PURPLE = (150, 0, 255)
CYAN   = (0, 255, 255)
WHITE  = (255, 255, 255)
RED    = (255, 0, 0)
