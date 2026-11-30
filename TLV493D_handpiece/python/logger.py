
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

# ==================================================
# EXPECTED CSV HEADER (13 COLUMNS)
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

    "missed_samples"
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
print(f"Expected columns: {EXPECTED_COLUMNS}")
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
    raise SystemExit(1)

# ESP32 may reset when serial connection opens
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

start_pc_time = time.time()

# ==================================================
# MAIN LOGGER
# ==================================================

try:

    print("\nConnected to ESP32.")
    print("Waiting for measurements...\n")

    while True:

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
                print("Recording started!\n")

                continue

            # Header was missed: detect first data row

            if len(values) == EXPECTED_COLUMNS:

                try:
                    int(values[0])
                    int(values[1])
                except ValueError:
                    continue

                writer.writerow(
                    ["pc_time_iso"] + EXPECTED_HEADER
                )

                header_received = True

                print("\nWARNING: Header was missed.")
                print("Reconstructed header.")
                print("Recording started!\n")

            else:
                print(
                    f"Unexpected line: {line}"
                )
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

        try:

            sample_id = int(values[0])
            timestamp_us = int(values[1])
            missed = int(values[12])

        except (ValueError, IndexError):

            malformed_rows += 1
            continue

        # ------------------------------------------
        # DETECT MISSING SAMPLES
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

            print(
                f"Samples: {samples_saved:7d} | "
                f"Rate: {actual_rate:5.2f} Hz | "
                f"ESP32 missed ticks: {reported_missed}",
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
    print(f"Recording duration:  {elapsed:.2f} s")

    if elapsed > 0:
        print(
            f"Average rate:        "
            f"{samples_saved / elapsed:.2f} Hz"
        )

    print(f"\nCSV file: {filename}")
    print("===================================")
