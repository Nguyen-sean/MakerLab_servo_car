# esp_tcp_client.py — ESP32-C3 MicroPython
# Wi-Fi -> TCP tới PC -> nhận lệnh text -> điều khiển mecanum + LED

import time, sys, gc, network, socket
from machine import Pin, PWM

# ========= WIFI =========
SSID = "HshopLTK"
PASSWORD = "HshopLTK@2311"

# ========= PC BRIDGE =========
PC_HOST = "192.168.1.189"   # <<< ĐỔI thành IP PC của bạn
PC_PORT = 9001              # <<< ĐỔI cho khớp TCP_PORT bên PC (9000/9001 tùy bạn)

# ========= SERVO / MECANUM =========
SERVO_FREQ = 50
NEUTRAL_US = 1500
MIN_US = 1000
MAX_US = 2000

# Mapping giống ESP-NOW: FL=1, RL=2, FR=3, RR=4
# Thứ tự mảng: [FL, FR, RL, RR]
SERVO_PINS = [1, 3, 2, 4]
SERVO_REVERSE = [False, True, False, True]  # đảo FR, RR
SERVO_TRIM_US = [0, 0, 0, 0]
DEFAULT_SPEED = 75

# ========= LED =========
# Cố gắng lấy LED tích hợp; fallback GPIO8
LED_ACTIVE_LOW = True  # nếu LED board bạn sáng mức cao, đổi thành False
try:
    _LED = Pin("LED", Pin.OUT)   # nhiều board có alias này
except:
    _LED = Pin(8, Pin.OUT)       # phổ biến trên ESP32-C3

def led_on():
    _LED.value(0 if LED_ACTIVE_LOW else 1)

def led_off():
    _LED.value(1 if LED_ACTIVE_LOW else 0)

def led_toggle():
    _LED.value(1 - _LED.value())

# ========= TIỆN ÍCH =========
def _clip(v, lo, hi): return lo if v < lo else hi if v > hi else v

def _speed_to_us(speed):
    speed = _clip(speed, -100, 100)
    if speed >= 0:
        return int(NEUTRAL_US + (speed/100)*(MAX_US-NEUTRAL_US))
    else:
        return int(NEUTRAL_US + (speed/100)*(NEUTRAL_US-MIN_US))

# ========= ROBOT =========
class MecanumRobot:
    def __init__(self, pins):
        self.pwms = []
        self.reverse = SERVO_REVERSE[:]
        self.trim = SERVO_TRIM_US[:]
        self.default_speed = DEFAULT_SPEED
        for p in pins:
            pwm = PWM(Pin(p), freq=SERVO_FREQ)
            self._write_us(pwm, NEUTRAL_US)
            self.pwms.append(pwm)
        self.stop()

    def _write_us(self, pwm, us):
        us = _clip(us, MIN_US, MAX_US)
        try:
            pwm.duty_ns(us * 1000)
        except:
            try:
                duty = int(us * 65535 // 20000)
                pwm.duty_u16(duty)
            except:
                duty10 = int(us * 1023 // 20000)
                if duty10 < 0: duty10 = 0
                if duty10 > 1023: duty10 = 1023
                pwm.duty(duty10)

    def _set(self, i, speed):
        if i < 0 or i >= len(self.pwms): return
        if self.reverse[i]: speed = -speed
        us = _speed_to_us(speed) + self.trim[i]
        self._write_us(self.pwms[i], us)

    def move(self, vx, vy, wz):
        fl = vy + vx - wz
        rl = vy - vx - wz
        fr = vy - vx + wz
        rr = vy + vx + wz
        self._set(0, _clip(fl, -100, 100))  # FL
        self._set(1, _clip(fr, -100, 100))  # FR (đảo bởi reverse)
        self._set(2, _clip(rl, -100, 100))  # RL
        self._set(3, _clip(rr, -100, 100))  # RR (đảo bởi reverse)

    def stop(self):
        for i in range(4): self._set(i, 0)

    def exec(self, cmd):
        s = self.default_speed
        if   cmd == 'forward':     self.move(0,  s, 0)
        elif cmd == 'backward':    self.move(0, -s, 0)
        elif cmd == 'left':        self.move(-s, 0, 0)
        elif cmd == 'right':       self.move( s, 0, 0)
        elif cmd == 'turn_left':   self.move(0, 0, -s)
        elif cmd == 'turn_right':  self.move(0, 0,  s)
        elif cmd == 'stop':        self.stop()

    def set_speed(self, s):
        self.default_speed = int(_clip(s, 0, 100))

# ========= WIFI / TCP =========
def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    if not wlan.active(): wlan.active(True)
    if not wlan.isconnected():
        print("WiFi connecting...", end="")
        wlan.connect(SSID, PASSWORD)
        t0 = time.ticks_ms()
        while not wlan.isconnected():
            print(".", end="")
            time.sleep(0.5)
            if time.ticks_diff(time.ticks_ms(), t0) > 20000:
                print("\nWiFi timeout"); raise SystemExit
    ip = wlan.ifconfig()[0]
    print("\nWiFi OK:", ip)
    return ip

def tcp_connect():
    while True:
        try:
            s = socket.socket()
            s.connect((PC_HOST, PC_PORT))
            s.settimeout(1.0)  # timeout ngắn để failsafe, KHÔNG đóng khi timeout
            print("TCP connected to", PC_HOST, PC_PORT)
            return s
        except Exception as e:
            print("TCP retry in 2s:", e)
            time.sleep(2)

def run():
    connect_wifi()
    robot = MecanumRobot(SERVO_PINS)
    led_off()  # mặc định tắt

    while True:
        s = tcp_connect()
        try:
            try:
                s.send(b"HELLO_FROM_ESP\n")
            except:
                pass

            buf = b""
            last_rx = time.ticks_ms()

            while True:
                try:
                    chunk = s.recv(256)  # sẽ timeout 1s nếu rảnh
                    if not chunk:
                        raise OSError("server closed")
                    buf += chunk

                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        cmd = line.decode().strip()
                        if not cmd:
                            continue

                        if cmd.startswith("speed:"):
                            try:
                                robot.set_speed(int(cmd.split(":", 1)[1]))
                            except: pass

                        elif cmd.startswith("vector:"):
                            try:
                                payload = cmd.split(":", 1)[1]
                                vx, vy, wz = [int(x) for x in payload.split(",")]
                                vx = _clip(vx, -100, 100)
                                vy = _clip(vy, -100, 100)
                                wz = _clip(wz, -100, 100)
                                robot.move(vx, vy, wz)
                            except: pass

                        elif cmd == "led:on":
                            led_on()
                        elif cmd == "led:off":
                            led_off()
                        elif cmd == "led:toggle":
                            led_toggle()

                        else:
                            robot.exec(cmd)

                        last_rx = time.ticks_ms()
                        gc.collect()

                except OSError as e:
                    code = e.args[0] if e.args else -1
                    # Timeout/EAGAIN: giữ kết nối, chỉ failsafe stop sau 2s không lệnh
                    if code in (110, 116, 11):
                        if time.ticks_diff(time.ticks_ms(), last_rx) > 2000:
                            robot.stop()
                        continue
                    # Lỗi thật sự -> reconnect
                    raise

        except Exception as e:
            print("TCP error:", e)
        finally:
            try: s.close()
            except: pass
            robot.stop()
            time.sleep(1)

if __name__ == "__main__":
    run()
