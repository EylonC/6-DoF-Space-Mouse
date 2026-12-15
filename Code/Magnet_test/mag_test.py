import time
import board
import busio
import adafruit_mlx90393
import math
import digitalio
import ulab.numpy as np
import usb_hid
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keycode import Keycode

#ANSI Color Codes
RESET = "\033[0m"
RED = "\033[31m"
GREEN = "\033[32m"
BLUE = "\033[34m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
MAGENTA_BRIGHT = "\033[95m"
CYAN = "\033[36m"

def get_devices(i2c):
    # Lock the bus before scanning
    while not i2c.try_lock():
        pass

    try:
        print("Scanning I2C bus for active devices...")
        devices = i2c.scan()
        return [int(hex(device), 16) for device in devices]
                   
    finally:
        # Always unlock the bus when finished
        i2c.unlock()

# Valid Hardware I2C pins for Pico: GP1 is SCL, GP0 is SDA
print("1. Initializing I2C bus 0 (GP0/GP1)...")
i2c = busio.I2C(scl=board.GP1, sda=board.GP0)

devs = get_devices(i2c)

print(f"Found {len(devs)} devices: {devs}")

sensors = []
for idx, dev in enumerate(devs):
    print(f"Connecting Sensor {idx}...")
    sensors.append(adafruit_mlx90393.MLX90393(i2c, address=dev, gain=adafruit_mlx90393.GAIN_1X))
    sensors[-1].display_status()

print("All sensors connected successfully!")

button = digitalio.DigitalInOut(board.GP2)
button.direction = digitalio.Direction.INPUT
button.pull = digitalio.Pull.UP

RELEASE_DELAY = 0.3
last_pressed_time = 0

# smooth_yaw = 0.0
YAW_GAIN = 3.0
CROSS_COUPLING = 0.2

#Weighted moving average (WMA) controls
WMA_SAMPLES = 4
WMA_HEAVY_COUNT = 2
WMA_HEAVY_WEIGHT = 3
d_history = []

W = [
    # Row 0: Pitch (S0_z minus average of S1_z and S2_z)
    [ 0.0,  0.0,  1.0,   0.0,  0.0, -0.5,   0.0,  0.0, -0.5],
    # Row 1: Roll (S1_z minus S2_z)
    [ 0.0,  0.0,  0.0,   0.0,  0.0,  1.0,   0.0,  0.0, -1.0],
    # Row 2: Yaw (S1_x minus S2_x, with gain and roll cross-coupling correction)
    [ 0.0,  0.0,  0.0,   YAW_GAIN, 0.0, -CROSS_COUPLING*YAW_GAIN, -YAW_GAIN, 0.0, CROSS_COUPLING*YAW_GAIN],
    # Row 3: Trans X (Averaged across fixed S0, S1, S2 X axes)
    [-1.0/3.0, 0.0, 0.0,  1.0/3.0, 0.0, 0.0,  1.0/3.0, 0.0, 0.0],
    # Row 4: Trans Y (Averaged across fixed S0, S1, S2 Y axes)
    [0.0, -1.0/3.0, 0.0,  0.0, 1.0/3.0, 0.0,  0.0, 1.0/3.0, 0.0],
    # Row 5: Trans Z (Averaged across S0, S1, S2 Z axes)
    [0.0,  0.0,  1.0/3.0, 0.0,  0.0, 1.0/3.0,  0.0,  0.0, 1.0/3.0]
]

NCH = 3 * len(sensors)
smoothed = [0.0] * 6
out_deadband = [15.0, 15.0, 20.0, 20.0, 20.0, 20.0] # Deadbands for [pitch, roll, yaw, tx, ty, tz]

kbd = Keyboard(usb_hid.devices)

print("sensor reading")

#mu_0 / 4pi
physical_constant = 1e-7

#distance between sensors (IN METERS)
r_mm = 46.64
r = r_mm / 1000

print("Keep the SpaceMouse cap completely still...")
time.sleep(3)

print("Calibrating sensors...")
for sensor in sensors:
    for _ in range(3):
        _ = sensor.magnetic
        time.sleep(0.05)
"""
baseline_readings = []
for idx, sensor in enumerate(sensors):
    mx, my, mz = sensor.magnetic
    baseline_readings.append(np.array([mx, my, mz]))
"""

baseline_readings = []
for sensor in sensors:
    mx, my, mz = sensor.magnetic
    baseline_readings.extend([mx, my, mz])

print("Baseline locked in! Starting main loop...")

while True:
    try:
        current_time = time.monotonic()
        physical_pressed = not button.value
        
        if physical_pressed:
            last_pressed_time = current_time
            shift_active = True
            kbd.press(Keycode.LEFT_SHIFT)
        else:
            if current_time - last_pressed_time < RELEASE_DELAY:
                shift_active = True
                kbd.press(Keycode.LEFT_SHIFT)
            else:
                shift_active = False
                kbd.release(Keycode.LEFT_SHIFT)

        magnetic_readings = ""
        magnetic_moments = ""
        delta_moments = []
        
        NOISE_THRESHOLD_TRANS = 20.0
        NOISE_THRESHOLD_ROT = 20.0
        
        for idx, sensor in enumerate(sensors):
            """
            

            delta_ut = vector - baseline_readings[idx]
            """
            
            components = sensor.magnetic
            vector = np.array(components)
            mx, my, mz = vector
            
            base_idx = idx * 3
            
            baseline_vector = np.array([
                baseline_readings[base_idx],
                baseline_readings[base_idx + 1],
                baseline_readings[base_idx + 2]
            ])
            
            delta_ut = vector - baseline_vector
            
            f_x = delta_ut[0] if abs(delta_ut[0]) > NOISE_THRESHOLD_ROT else 0.0
            f_y = delta_ut[1] if abs(delta_ut[1]) > NOISE_THRESHOLD_ROT else 0.0
            f_z = delta_ut[2] if abs(delta_ut[2]) > NOISE_THRESHOLD_TRANS else 0.0
            
            filtered_delta_ut = np.array([f_x, f_y, f_z])
            delta_moments.append(filtered_delta_ut)

            reading = (
                f"{BLUE}S{idx}: X: {mx:8.2f} μT Y: {my:8.2f} μT Z: {mz:8.2f} μT{RESET}"
            )
            
            m_x = ((mx * r ** 3) / physical_constant) / 2
            m_y = ((my * r ** 3) / physical_constant) / 2
            m_z = ((mz * r ** 3) / physical_constant) / 2
            
            moment = (
                f"{RED}S{idx}: m_X: {m_x:8.2f}, "
                f"m_Y: {m_y:8.2f}, "
                f"m_Z: {m_z:8.2f}{RESET}"
            )

            magnetic_readings += f"{reading:<55} | "
            magnetic_moments += f"{moment:<55} | "

            if sensor.last_status > adafruit_mlx90393.STATUS_OK:
                sensor.display_status()
                
        shift_status_str = f"{GREEN}[SHIFT: ON]{RESET}" if shift_active else f"{YELLOW}[SHIFT: OFF]{RESET}"

        print(f"{magnetic_readings}{shift_status_str}")
        print(magnetic_moments)
        """
        s0_fixed_x = -delta_moments[0][0]
        s0_fixed_y = -delta_moments[0][1]
        s0_fixed_z =  delta_moments[0][2]
        
        trans_x = (s0_fixed_x + delta_moments[1][0] + delta_moments[2][0]) / 3.0
        trans_y = (s0_fixed_y + delta_moments[1][1] + delta_moments[2][1]) / 3.0
        trans_z = (s0_fixed_z + delta_moments[1][2] + delta_moments[2][2]) / 3.0
        
        pitch = s0_fixed_z - ((delta_moments[1][2] + delta_moments[2][2]) / 2.0)
        roll = delta_moments[1][2] - delta_moments[2][2]
        
        raw_yaw = (delta_moments[1][0] - delta_moments[2][0]) * YAW_GAIN
        
        ALPHA_YAW = 0.4
        smooth_yaw = (ALPHA_YAW * raw_yaw) + ((1.0 - ALPHA_YAW) * smooth_yaw)
        
        if abs(smooth_yaw) < 3.0:
            smooth_yaw = 0.0
        """
        
        # Flatten current sensor readings into a 9-item list
        raw = []
        for sensor in sensors:
            mx, my, mz = sensor.magnetic
            raw.extend([mx, my, mz])

        # Delta from rest baseline
        d = [raw[idx] - baseline_readings[idx] for idx in range(NCH)]
        
        # Apply Sensor 0's 180° axis inversion directly to its X and Y deltas
        d[0] = -d[0]
        d[1] = -d[1]
        
        # --- WEIGHTED MOVING AVERAGE FILTER ---
        max_samples = max(1, int(WMA_SAMPLES))
        heavy_count = max(0, min(int(WMA_HEAVY_COUNT), max_samples))
        heavy_weight = max(0.0, float(WMA_HEAVY_WEIGHT))
        
        d_history.append(d)
        if len(d_history) > max_samples:
            d_history.pop(0)
            
        n_hist = len(d_history)
        heavy_start = max(0, n_hist - heavy_count)
        raw_weights = [
            heavy_weight if idx >= heavy_start else 1.0
            for idx in range(n_hist)
        ]
        weight_total = sum(raw_weights) if sum(raw_weights) > 0 else 1.0
        norm_weights = [w / weight_total for w in raw_weights]
        
        d_wma = [
            sum(norm_weights[idx] * d_history[idx][j] for idx in range(n_hist))
            for j in range(NCH)
        ]
        
        # --- MATRIX MIXING (Replaces manual arithmetic) ---
        o = [sum(W[k][j] * d[j] for j in range(NCH)) for k in range(6)]

        # Apply exponential smoothing and output deadbands
        ALPHA_SMOOTH = 0.4
        final = [0.0] * 6
        for k in range(6):
            smoothed[k] += ALPHA_SMOOTH * (o[k] - smoothed[k])
            val = smoothed[k]
            if abs(val) < out_deadband[k]:
                final[k] = 0.0
            else:
                final[k] = val

        pitch, roll, smooth_yaw, trans_x, trans_y, trans_z = final
        
        for idx, dm in enumerate(delta_moments):
            print(f"{MAGENTA}S{idx} ΔμT: {dm[0]:8.2f}, {dm[1]:8.2f}, {dm[2]:8.2f}{RESET}")
            
        print(f"{GREEN}mag trans: X: {trans_x:+5.0f}, Y: {trans_y:+5.0f}, Z: {trans_z:+5.0f}{RESET}")
        print(f"{YELLOW}mag pitch: {pitch:+5.0f}{RESET}")
        print(f"{CYAN}mag roll: {roll:+5.0f}{RESET}")
        print(f"{MAGENTA_BRIGHT}mag yaw: {smooth_yaw:+5.0f}{RESET}")
                
        print("-" * 80)

    except OSError:
        print("I2C Glitch..... retrying....")

    time.sleep(0.25)