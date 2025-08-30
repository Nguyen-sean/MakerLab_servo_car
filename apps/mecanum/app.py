# /apps/mecanum/app.py
# ESP32-C3 MicroPython — WebSocket + 4 bánh mecanum (servo quay liên tục)
# Thư mục dự án riêng: /apps/mecanum/  (chứa app.py, microdot.py, websocket.py)
# LƯU Ý NGUỒN: Servo cần nguồn 5V riêng (≥2–3A), nối GND chung với ESP32-C3.

import time, sys as _sys, gc, network
from machine import Pin, PWM

# --- BẢO ĐẢM import các module trong cùng thư mục dự án ---
APP_DIR = '/apps/mecanum'  # Đổi nếu bạn đặt thư mục khác
if APP_DIR not in _sys.path:
    _sys.path.insert(0, APP_DIR)

from microdot import Microdot, Response
# microdot.py sẽ tự import WebSocket từ websocket.py khi handshake WS

# ====================== WIFI ======================
WIFI_SSID = "HshopLTK"
WIFI_PASSWORD = "HshopLTK@2311"

# ====================== SERVO / MECANUM CONFIG ======================
SERVO_FREQ = 50                 # 50Hz (20ms)
NEUTRAL_US = 1500               # 1.5ms = dừng
MIN_US = 1000
MAX_US = 2000

# Mapping theo ESP-NOW của bạn:
# FL=GPIO1, RL=GPIO2, FR=GPIO3, RR=GPIO4
# Thứ tự mảng dùng trong code: [FL, FR, RL, RR]
SERVO_PINS = [1, 3, 2, 4]

# Đảo chiều 2 bánh phải giống: set_speed(servos["FR"], -fr), set_speed(servos["RR"], -rr)
SERVO_REVERSE = [False, True, False, True]

# Cân chỉnh lệch neutral (µs) cho từng bánh (nếu xe bị trôi khi stop)
SERVO_TRIM_US = [0, 0, 0, 0]

# Tốc độ mặc định khi bấm nút (0..100)
DEFAULT_SPEED = 75

# ====================== GIAO DIỆN WEB ======================
HTML_PAGE = """<!DOCTYPE html><html lang="vi"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">
<title>ESP32-C3 Mecanum Control</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;margin:0;padding:20px;background:#f5f7fb}
h1{margin:6px 0 12px;color:#222}
#status{margin-bottom:12px;font-weight:700;color:#d9534f}
.controls{display:grid;grid-template-columns:repeat(3,100px);grid-gap:12px;justify-content:center;align-items:center;margin-top:10px}
.btn{width:100px;height:100px;border:0;border-radius:16px;background:#fff;box-shadow:0 4px 12px rgba(0,0,0,.12);font-size:28px;cursor:pointer}
.btn:active{transform:scale(.98);background:#4CAF50;color:#fff}
.stop{background:#d9534f;color:#fff}.stop:active{background:#c9302c}
.row{display:flex;gap:10px;justify-content:center;align-items:center;margin-top:10px}
.slider{width:280px}
.info{font-size:12px;color:#666;margin-top:6px;text-align:center}
</style></head><body>
<h1>Điều khiển Robot Mecanum</h1>
<div id="status">Đang kết nối...</div>
<div class="row">
  <label>Tốc độ: <span id="speedVal">75</span>%</label>
  <input type="range" id="speed" class="slider" min="20" max="100" value="75">
</div>
<div class="controls">
  <div></div><button id="forward" class="btn">▲</button><div></div>
  <button id="left" class="btn">◄</button><button id="stop" class="btn stop">■</button><button id="right" class="btn">►</button>
  <button id="turn-left" class="btn">↶</button><button id="backward" class="btn">▼</button><button id="turn-right" class="btn">↷</button>
</div>
<div class="info">Giữ nút để chạy, thả để dừng. Trang tự kết nối lại nếu mạng rớt.</div>
<script>
let ws; const statusElem=document.getElementById('status');
const speedSlider=document.getElementById('speed'); const speedVal=document.getElementById('speedVal');
function connect(){
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onopen = ()=>{statusElem.textContent='Đã kết nối';statusElem.style.color='#2e7d32'; ws.send('hello'); ws.send('speed:'+speedSlider.value);};
  ws.onclose = ()=>{statusElem.textContent='Mất kết nối. Đang thử lại...';statusElem.style.color='#d9534f'; setTimeout(connect,1500);};
  ws.onerror = ()=>{try{ws.close()}catch(e){}};
  ws.onmessage = (e)=>{ /* console.log('WS:', e.data); */ };
}
function send(cmd){ if(ws && ws.readyState===WebSocket.OPEN){ ws.send(cmd); } }
const m={'forward':'forward','backward':'backward','left':'left','right':'right','turn-left':'turn_left','turn-right':'turn_right'};
for(const [id,cmd] of Object.entries(m)){
  const b=document.getElementById(id);
  b.addEventListener('mousedown',()=>send(cmd));
  b.addEventListener('touchstart',e=>{e.preventDefault();send(cmd);});
  const stop=()=>send('stop');
  b.addEventListener('mouseup',stop); b.addEventListener('mouseleave',stop); b.addEventListener('touchend',stop);
}
document.getElementById('stop').addEventListener('click',()=>send('stop'));
speedSlider.addEventListener('input',()=>{speedVal.textContent=speedSlider.value; send('speed:'+speedSlider.value);});
connect();
</script>
</body></html>
"""

# ====================== TIỆN ÍCH PWM ======================
def _clip(v, lo, hi):
    return lo if v < lo else hi if v > hi else v

def _speed_to_us(speed):
    # speed: -100..100  →  pulse µs quanh 1.5ms
    speed = _clip(speed, -100, 100)
    if speed >= 0:
        return int(NEUTRAL_US + (speed / 100) * (MAX_US - NEUTRAL_US))
    else:
        return int(NEUTRAL_US + (speed / 100) * (NEUTRAL_US - MIN_US))

# ====================== LỚP ROBOT MECANUM ======================
class MecanumRobot:
    def __init__(self, pins):
        self.pwms = []
        self.reverse = SERVO_REVERSE[:]
        self.trim = SERVO_TRIM_US[:]
        self.default_speed = DEFAULT_SPEED
        for p in pins:
            pwm = PWM(Pin(p), freq=SERVO_FREQ)
            self._write_us(pwm, NEUTRAL_US)  # an toàn khi khởi động
            self.pwms.append(pwm)
        self.stop()

    def _write_us(self, pwm, us):
        us = _clip(us, MIN_US, MAX_US)
        # Ưu tiên duty_ns (chính xác), fallback duty_u16, rồi duty(0..1023)
        try:
            pwm.duty_ns(us * 1000)
        except:
            try:
                duty = int(us * 65535 // 20000)  # 20ms chu kỳ
                pwm.duty_u16(duty)
            except:
                duty10 = int(us * 1023 // 20000)
                pwm.duty(_clip(duty10, 0, 1023))

    def _set_servo_speed(self, i, speed):
        if i < 0 or i >= len(self.pwms): return
        if self.reverse[i]: speed = -speed
        us = _speed_to_us(speed) + self.trim[i]
        self._write_us(self.pwms[i], us)

    def move(self, vx, vy, wz):
        # Công thức TRỘN giống bản ESP-NOW:
        # fl = vy + vx - omega
        # rl = vy - vx - omega
        # fr = vy - vx + omega
        # rr = vy + vx + omega
        fl = vy + vx - wz
        rl = vy - vx - wz
        fr = vy - vx + wz
        rr = vy + vx + wz

        # Thứ tự [FL, FR, RL, RR]
        self._set_servo_speed(0, _clip(fl, -100, 100))  # FL
        self._set_servo_speed(1, _clip(fr, -100, 100))  # FR (đảo bằng SERVO_REVERSE)
        self._set_servo_speed(2, _clip(rl, -100, 100))  # RL
        self._set_servo_speed(3, _clip(rr, -100, 100))  # RR (đảo bằng SERVO_REVERSE)

    def stop(self):
        for i in range(4):
            self._set_servo_speed(i, 0)

    def execute(self, cmd):
        s = self.default_speed
        # Map nút: vy = tiến/lùi, vx = trái/phải, wz = quay
        if   cmd == 'forward':     self.move(0,  s, 0)   # vy+
        elif cmd == 'backward':    self.move(0, -s, 0)   # vy-
        elif cmd == 'left':        self.move(-s, 0, 0)   # vx-
        elif cmd == 'right':       self.move( s, 0, 0)   # vx+
        elif cmd == 'turn_left':   self.move(0, 0, -s)
        elif cmd == 'turn_right':  self.move(0, 0,  s)
        elif cmd == 'stop':        self.stop()

    def set_speed(self, s):
        self.default_speed = int(_clip(s, 0, 100))

    def cleanup(self):
        for p in self.pwms:
            try: p.deinit()
            except: pass

# ====================== WIFI & SERVER ======================
def _connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    if not wlan.active(): wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to WiFi", end="")
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        t0 = time.ticks_ms()
        while not wlan.isconnected():
            print(".", end="")
            time.sleep(0.5)
            if time.ticks_diff(time.ticks_ms(), t0) > 20000:
                print("\nWiFi timeout. Rebooting...")
                raise SystemExit
    ip = wlan.ifconfig()[0]
    print("\nConnected! IP:", ip)
    return ip

app = Microdot()
Response.default_content_type = 'text/html'
robot = MecanumRobot(SERVO_PINS)

@app.route('/')
def index(req):
    return HTML_PAGE, 200, {'Content-Type': 'text/html'}

@app.route('/health')
def health(req):
    return 'OK', 200, {'Content-Type': 'text/plain'}

@app.route('/stop', methods=['GET', 'POST'])
def http_stop(req):
    robot.stop()
    return 'stopped', 200, {'Content-Type': 'text/plain'}

@app.websocket('/ws')
def ws_handler(req, ws):
    print("WS connected:", req.client_addr)
    try:
        while True:
            cmd = ws.receive()   # None nếu client đóng/timeout → thoát
            if not cmd:
                break

            # Hỗ trợ:
            #  - 'forward'/'backward'/'left'/'right'/'turn_left'/'turn_right'/'stop'
            #  - 'speed:NN' (0..100)
            #  - 'vector:vx,vy,wz'  (mỗi -100..100)
            if cmd.startswith('speed:'):
                try:
                    robot.set_speed(int(cmd.split(':',1)[1]))
                except: pass
            elif cmd.startswith('vector:'):
                try:
                    payload = cmd.split(':',1)[1]
                    vx, vy, wz = [int(x) for x in payload.split(',')]
                    vx = _clip(vx, -100, 100); vy = _clip(vy, -100, 100); wz = _clip(wz, -100, 100)
                    robot.move(vx, vy, wz)
                except: pass
            else:
                robot.execute(cmd)

            try: ws.send('ok')
            except: pass

            gc.collect()
    except Exception as e:
        print("WS error:", e)
    finally:
        robot.stop()
        print("WS disconnected")

def main():
    ip = _connect_wifi()
    print("Open: http://%s" % ip)
    print("Servo pins [FL,FR,RL,RR]:", SERVO_PINS)
    try:
        app.run(host='0.0.0.0', port=80, debug=False)
    except KeyboardInterrupt:
        pass
    finally:
        robot.stop(); robot.cleanup()
        print("Server stopped.")
        gc.collect()

if __name__ == '__main__':
    main()
