# neopixel_effects.py
# ESP32-C3 + MicroPython + 16 NeoPixel tại chân 4
# 10 hiệu ứng: rainbow_cycle, color_wipe, theater_chase, breathe, twinkle,
# sparkle, comet, larson_scanner, sine_wave, fire_flicker

import time, math
from machine import Pin
import neopixel
try:
    import urandom as random
except ImportError:
    import random

# ==== Cấu hình strip ====
PIN = 4          # Chân dữ liệu NeoPixel
NUM = 16         # Số LED
BRIGHTNESS = 0.4 # 0.0 .. 1.0 (giảm để đỡ chói và tiết kiệm pin)

np = neopixel.NeoPixel(Pin(PIN, Pin.OUT), NUM)

# ==== Tiện ích chung ====
def scale_color(c, b=BRIGHTNESS):
    r, g, b0 = c
    return (int(r * b) & 0xFF, int(g * b) & 0xFF, int(b0 * b) & 0xFF)

def clear(show=True):
    for i in range(NUM):
        np[i] = (0, 0, 0)
    if show:
        np
