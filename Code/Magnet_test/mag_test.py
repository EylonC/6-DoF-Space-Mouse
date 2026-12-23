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
        
        for idx, sensor in enumerate(sensors):           
            components = sensor.magnetic
            vector = np.array(components)
            mx, my, mz = vector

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
        
#         for idx, dm in enumerate(delta_moments):
#             print(f"{MAGENTA}S{idx} ΔμT: {dm[0]:8.2f}, {dm[1]:8.2f}, {dm[2]:8.2f}{RESET}")
#             
#         print(f"{GREEN}mag trans: X: {trans_x:+5.0f}, Y: {trans_y:+5.0f}, Z: {trans_z:+5.0f}{RESET}")
#         print(f"{YELLOW}mag pitch: {pitch:+5.0f}{RESET}")
#         print(f"{CYAN}mag roll: {roll:+5.0f}{RESET}")
#         print(f"{MAGENTA_BRIGHT}mag yaw: {smooth_yaw:+5.0f}{RESET}")
                
        print("-" * 165)

    except OSError:
        print("I2C Glitch..... retrying....")

    time.sleep(0.25)