
import serial
import csv
import os
import time
from datetime import datetime

# ==================================================
# CONFIGURATION
# ==================================================

SERIAL_PORT = "COM6"
BAUD_RATE = 115200

OUTPUT_DIR = "data"
EXPECTED_RATE_HZ = 20
FLUSH_EVERY = 20

# A sensor that repeats exactly the same Bx/By/Bz this many samples in a row is stuck
# (20 samples = 1 s at 20 Hz). A working sensor never does this.
STUCK_WARN_SAMPLES = 20

# A stuck sensor counts as working again after this many readings in a row that change
# (5 samples = 0.25 s at 20 Hz)
RECOVER_SAMPLES = 5

# Position of the Bx value of every sensor in one ESP32 row (By and Bz follow directly)
SENSOR_FIRST_B_COLUMN = {"s1": 3, "s2": 8, "s3": 13}

# ==================================================
# CSV HEADER (19 ESP32 COLUMNS)
# ==================================================

EXPECTED_HEADER = [
    "sample_id",
    "timestamp_us",

    "s1_valid",
    "s1_Bx_mT",
    "s1_By_mT",
    "s1_Bz_mT",
    "s1_temp_C",

    "s2_valid",
    "s2_Bx_mT",
    "s2_By_mT",
    "s2_Bz_mT",
    "s2_temp_C",

    "s3_valid",
    "s3_Bx_mT",
    "s3_By_mT",
    "s3_Bz_mT",
    "s3_temp_C",

    "missed_samples",
    "grip"
]

EXPECTED_COLUMNS = len(EXPECTED_HEADER)

# ==================================================
# INITIALIZATION
# ==================================================

os.makedirs(OUTPUT_DIR, exist_ok=True)

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

filename = os.path.join(
    OUTPUT_DIR,
    f"magnetic_calibration_{timestamp}.csv"
)

print("===================================")
print("      MAGNETOMETER DATA LOGGER")
print("===================================")
print(f"Serial port: {SERIAL_PORT}")
print(f"Baud rate:   {BAUD_RATE}")
print(f"Sample rate: {EXPECTED_RATE_HZ} Hz")
print(f"ESP32 columns: {EXPECTED_COLUMNS}")
print(f"Saved columns: {EXPECTED_COLUMNS + 1}")
print(f"Output file: {filename}")
print("===================================")

# ==================================================
# SERIAL CONNECTION
# ==================================================

try:
    ser = serial.Serial(
        SERIAL_PORT,
        BAUD_RATE,
        timeout=1
    )

except serial.SerialException as e:
    print("\nERROR: Could not open serial port!")
    print(e)
    print("\nCheck:")
    print("- Correct COM port")
    print("- PlatformIO Serial Monitor is closed")
    print("- No other application uses the port")

    raise SystemExit(1)

# Allow ESP32 to initialize
time.sleep(2)

# ==================================================
# CSV FILE
# ==================================================

csv_file = open(
    filename,
    "w",
    newline="",
    buffering=1
)

writer = csv.writer(csv_file)

header_received = False

samples_saved = 0
malformed_rows = 0
last_sample_id = None
reported_missed = 0

# For the stuck-sensor check:
#   last_readings  = last Bx/By/Bz of every sensor
#   repeat_count   = how many times in a row the same reading came again
#   change_count   = how many readings in a row were different from the one before
#   stuck_sensors  = sensors that are stuck right now
#   ever_stuck     = sensors that were stuck at any time (for the final summary)
#   stuck_start    = sample number where the sensor froze
last_readings = {}
repeat_count = {name: 0 for name in SENSOR_FIRST_B_COLUMN}
change_count = {name: 0 for name in SENSOR_FIRST_B_COLUMN}
stuck_sensors = set()
ever_stuck = set()
stuck_start = {}

start_pc_time = time.time()

# ==================================================
# MAIN LOGGER
# ==================================================

try:

    print("\nConnected to ESP32.")
    print("Waiting for measurements...\n")

    while True:

        # ------------------------------------------
        # READ SERIAL LINE
        # ------------------------------------------

        raw_line = ser.readline()

        if not raw_line:
            continue

        line = raw_line.decode(
            "utf-8",
            errors="replace"
        ).strip()

        if not line:
            continue

        # ------------------------------------------
        # METADATA
        # ------------------------------------------

        if line.startswith("#"):
            print(line)
            continue

        # ------------------------------------------
        # CSV PARSING
        # ------------------------------------------

        try:
            values = next(csv.reader([line]))
        except csv.Error:
            malformed_rows += 1
            continue

        # ------------------------------------------
        # HEADER DETECTION
        # ------------------------------------------

        if not header_received:

            if (
                len(values) == EXPECTED_COLUMNS
                and values[0].strip() == "sample_id"
            ):

                writer.writerow(
                    ["pc_time_iso"] + values
                )

                header_received = True

                print("\nCSV HEADER DETECTED")
                print(f"Columns: {EXPECTED_COLUMNS}")
                print("Recording started!\n")

                continue

            # Header was missed: detect first data row

            if len(values) == EXPECTED_COLUMNS:

                try:
                    int(values[0])
                    int(values[1])

                except ValueError:
                    print(f"Unexpected line: {line}")
                    continue

                writer.writerow(
                    ["pc_time_iso"] + EXPECTED_HEADER
                )

                header_received = True

                print("\nWARNING: CSV header was missed.")
                print("Reconstructed header.")
                print("Recording started!\n")

            else:
                print(f"Unexpected line: {line}")
                continue

        # ------------------------------------------
        # VALIDATE ROW
        # ------------------------------------------

        if len(values) != EXPECTED_COLUMNS:

            malformed_rows += 1

            print(
                f"\nWARNING: Received {len(values)} "
                f"columns, expected {EXPECTED_COLUMNS}"
            )

            continue

        # ------------------------------------------
        # VALIDATE DATA
        # ------------------------------------------

        try:

            sample_id = int(values[0])
            timestamp_us = int(values[1])
            missed = int(values[17])
            grip = int(values[18])

        except (ValueError, IndexError):

            malformed_rows += 1
            continue

        # ------------------------------------------
        # DETECT MISSING SAMPLE IDS
        # ------------------------------------------

        if last_sample_id is not None:

            gap = sample_id - last_sample_id - 1

            if gap > 0:
                print(
                    f"\nWARNING: {gap} missing samples "
                    f"before sample {sample_id}"
                )

        last_sample_id = sample_id

        reported_missed += missed

        # ------------------------------------------
        # DETECT STUCK SENSORS
        # ------------------------------------------

        for name, first in SENSOR_FIRST_B_COLUMN.items():

            reading = tuple(values[first:first + 3])   # Bx, By, Bz as text

            if reading == last_readings.get(name):
                repeat_count[name] += 1
                change_count[name] = 0
            else:
                repeat_count[name] = 0
                change_count[name] += 1

            last_readings[name] = reading

            if name not in stuck_sensors:

                # repeat_count = repeats, so +1 = number of identical readings
                if repeat_count[name] + 1 >= STUCK_WARN_SAMPLES:

                    stuck_sensors.add(name)
                    ever_stuck.add(name)
                    stuck_start[name] = sample_id - repeat_count[name]

                    seconds = STUCK_WARN_SAMPLES / EXPECTED_RATE_HZ

                    print(
                        f"\n\n\aWARNING: sensor {name} is STUCK "
                        f"(same reading for {seconds:.0f} s, sample {sample_id}).\n"
                        f"The firmware tries to restart it. Watch for "
                        f"'sensor {name} is WORKING AGAIN'.\n"
                        f"If that does not appear within a few seconds, "
                        f"stop with Ctrl+C and record again.\n"
                    )

            # Sensor was stuck, but its values change again -> it works again
            elif change_count[name] >= RECOVER_SAMPLES:

                stuck_sensors.discard(name)

                stuck_seconds = (sample_id - stuck_start[name]) / EXPECTED_RATE_HZ

                print(
                    f"\n\nOK: sensor {name} is WORKING AGAIN "
                    f"(sample {sample_id}). "
                    f"It was stuck for about {stuck_seconds:.1f} s; "
                    f"those rows are useless.\n"
                )

        # ------------------------------------------
        # PC TIMESTAMP
        # ------------------------------------------

        pc_timestamp = datetime.now().isoformat(
            timespec="milliseconds"
        )

        # ------------------------------------------
        # SAVE CSV ROW
        # ------------------------------------------

        writer.writerow(
            [pc_timestamp] + values
        )

        samples_saved += 1

        # ------------------------------------------
        # PERIODIC FLUSH
        # ------------------------------------------

        if samples_saved % FLUSH_EVERY == 0:

            csv_file.flush()

            elapsed = time.time() - start_pc_time

            actual_rate = (
                samples_saved / elapsed
                if elapsed > 0 else 0
            )

            stuck_text = (
                " | STUCK: " + ", ".join(sorted(stuck_sensors))
                if stuck_sensors else ""
            )

            print(
                f"Samples: {samples_saved:7d} | "
                f"Rate: {actual_rate:5.2f} Hz | "
                f"Grip: {grip:4d} | "
                f"ESP32 missed ticks: {reported_missed}"
                f"{stuck_text}",
                end="\r"
            )

# ==================================================
# STOP LOGGER
# ==================================================

except KeyboardInterrupt:

    print("\n\nLogging stopped by user.")

except serial.SerialException as e:

    print(f"\nSerial communication error: {e}")

finally:

    csv_file.flush()
    csv_file.close()

    ser.close()

    elapsed = time.time() - start_pc_time

    print("\n\n===================================")
    print("         LOGGING FINISHED")
    print("===================================")

    print(f"Samples saved:       {samples_saved}")
    print(f"Malformed rows:      {malformed_rows}")
    print(f"ESP32 missed ticks:  {reported_missed}")
    if not ever_stuck:
        stuck_summary = "none"
    else:
        stuck_summary = ", ".join(
            f"{name} ({'still stuck at the end' if name in stuck_sensors else 'recovered'})"
            for name in sorted(ever_stuck)
        )

    print(f"Stuck sensors:       {stuck_summary}")
    print(f"Recording duration:  {elapsed:.2f} s")

    if elapsed > 0:
        print(
            f"Average rate:        "
            f"{samples_saved / elapsed:.2f} Hz"
        )

    print(f"\nCSV file: {filename}")
    print("===================================")
