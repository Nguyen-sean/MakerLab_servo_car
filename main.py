from machine import Pin, PWM
import time, math, network
import espnow, struct

# ===================== Servo Mapping =====================
pins = {
    "FL": 1,   # trước trái
    "RL": 2,   # sau trái
    "FR": 3,   # trước phải
    "RR": 4    # sau phải
}

# Khởi tạo PWM cho servo
servos = {}
for name, pin in pins.items():
    pwm = PWM(Pin(pin))
    pwm.freq(50)   # tần số servo
    servos[name] = pwm

MAX_SPEED = 80   # tốc độ tối đa %
ROT_SPEED = 100   # tốc độ quay tối đa %

# ===================== Servo Control =====================
def set_speed(servo, speed):
    if speed > MAX_SPEED: speed = MAX_SPEED
    if speed < -MAX_SPEED: speed = -MAX_SPEED

    mid = 1500  # us khi dừng
    us = mid + int(speed * 5)  # scale ±100 -> ±500us
    us = max(1000, min(2000, us))  # giới hạn servo

    duty = int(us * 65535 // 20000)
    servo.duty_u16(duty)

def move_vector(vx, vy, omega):
    # Công thức điều khiển xe mecanum
    fl = vy + vx - omega
    rl = vy - vx - omega
    fr = vy - vx + omega
    rr = vy + vx + omega

    set_speed(servos["FL"], fl)
    set_speed(servos["RL"], rl)
    set_speed(servos["FR"], -fr)  # đảo chiều bánh phải
    set_speed(servos["RR"], -rr)

def stop():
    move_vector(0, 0, 0)

# ===================== ESP-NOW =====================
sta = network.WLAN(network.STA_IF)
sta.active(True)

e = espnow.ESPNow()
e.active(True)

print("🚗 Xe sẵn sàng nhận dữ liệu ESP-NOW...")

# ===================== Main Loop =====================
try:
    while True:
        host, msg = e.recv()
        if msg:  
            angle_r, mag_r, angle_l, mag_l = struct.unpack('ffff', msg)
            print("Nhận:", angle_r, mag_r, angle_l, mag_l)

            # --- Joystick trái: vx, vy ---
            if angle_l < 360:
                rad = math.radians(angle_l)
                vx = int(mag_l * MAX_SPEED * math.sin(rad))   # ngang
                vy = int(mag_l * MAX_SPEED * math.cos(rad))   # tiến/lùi
            else:
                vx, vy = 0, 0

            # --- Joystick phải: chỉ quay ---
            if angle_r < 360:
                rad_r = math.radians(angle_r)
                # 🔥 Đảo dấu tại đây để sửa ngược trái/phải
                omega = -int(mag_r * ROT_SPEED * math.cos(rad_r))
            else:
                omega = 0

            print("vx:", vx, "vy:", vy, "omega:", omega)

            move_vector(vx, vy, omega)

        time.sleep(0.02)  # 50Hz

except KeyboardInterrupt:
    stop()
    print("🚗 Dừng xe.")
