
#include <Arduino.h>
#include <Wire.h>
#include "TLx493D_inc.hpp"

using namespace ifx::tlx493d;

// ==================================================
// PIN CONFIGURATION
// ==================================================

// Three separate physical I2C connections
#define SDA_1 2
#define SCL_1 1

#define SDA_2 4
#define SCL_2 3

#define SDA_3 6
#define SCL_3 5

// Analog Hall sensor
#define GRIP_PIN 9

// ==================================================
// SAMPLING CONFIGURATION
// ==================================================

#define SAMPLE_RATE_HZ 20
#define SAMPLE_INTERVAL_US (1000000UL / SAMPLE_RATE_HZ)

// ==================================================
// SENSOR OBJECTS
// All three share the same hardware I2C controller.
// The controller is switched between pin pairs.
// ==================================================

TLx493D_A1B6 sensor1(Wire, TLx493D_IIC_ADDR_A0_e);
TLx493D_A1B6 sensor2(Wire, TLx493D_IIC_ADDR_A0_e);
TLx493D_A1B6 sensor3(Wire, TLx493D_IIC_ADDR_A0_e);

bool wireStarted = false;

// ==================================================
// I2C BUS SELECTION
// ==================================================

void selectI2CBus(uint8_t sda, uint8_t scl) {

    if (wireStarted) {
        Wire.end();
    }

    Wire.begin(sda, scl, 100000);

    wireStarted = true;
}

// ==================================================
// HARDWARE TIMER
// ==================================================

hw_timer_t *sampleTimer = nullptr;

volatile bool sampleRequested = false;
volatile uint32_t missedSamples = 0;

void IRAM_ATTR onTimer() {

    if (sampleRequested) {
        missedSamples++;
    }

    sampleRequested = true;
}

// ==================================================
// SENSOR DATA
// ==================================================

struct MagneticData {
    double x = 0;
    double y = 0;
    double z = 0;
    double temperature = 0;
    bool valid = false;
};

MagneticData mag1;
MagneticData mag2;
MagneticData mag3;

uint16_t grip = 0;

// ==================================================
// STUCK SENSOR DETECTION AND RESTART
// Sometimes a sensor stops measuring and keeps returning the same old
// values, while getMagneticFieldAndTemperature() still reports success.
// If a sensor returns exactly the same field AND temperature for
// STUCK_SAMPLES samples in a row, its configuration is written again
// (setDefaultConfig) so that it starts measuring again.
// The CSV output is not changed; every restart is reported as a "#" line,
// which the Python logger shows on screen but does not save.
// ==================================================

#define STUCK_SAMPLES 10           // 10 samples = 0.5 s at 20 Hz
#define RESTART_RETRY_SAMPLES 20   // if the sensor is still stuck: try again every 20 samples

struct StuckMonitor {
    double x = 0;
    double y = 0;
    double z = 0;
    double temperature = 0;
    bool hasPrevious = false;
    uint32_t repeats = 0;    // how often in a row the reading was identical to the one before
    uint32_t restarts = 0;   // how often this sensor was restarted
};

StuckMonitor stuck1;
StuckMonitor stuck2;
StuckMonitor stuck3;

// Call after every reading. Returns true when the sensor should be restarted now.
bool checkStuck(StuckMonitor &m, const MagneticData &d) {

    bool same = m.hasPrevious
        && d.x == m.x
        && d.y == m.y
        && d.z == m.z
        && d.temperature == m.temperature;

    m.repeats = same ? m.repeats + 1 : 0;

    m.x = d.x;
    m.y = d.y;
    m.z = d.z;
    m.temperature = d.temperature;
    m.hasPrevious = true;

    // repeats + 1 = number of identical readings in a row
    uint32_t identical = m.repeats + 1;

    if (identical < STUCK_SAMPLES) {
        return false;
    }

    // First restart when the limit is reached, then once every RESTART_RETRY_SAMPLES
    return ((identical - STUCK_SAMPLES) % RESTART_RETRY_SAMPLES) == 0;
}

// Write the default configuration to the sensor again.
// The I2C bus of this sensor must already be selected.
template <typename SensorType>
void restartSensor(SensorType &sensor, StuckMonitor &m, int sensorNumber, uint32_t sample) {

    m.restarts++;

    bool ok = sensor.setDefaultConfig();

    Serial.printf(
        "# Sensor %d stuck at sample %lu: restart #%lu %s\n",
        sensorNumber,
        (unsigned long)sample,
        (unsigned long)m.restarts,
        ok ? "done" : "FAILED"
    );
}

// ==================================================
// TIMING
// ==================================================

uint32_t startTimeUs = 0;
uint32_t sampleID = 0;

// ==================================================
// SETUP
// ==================================================

void setup() {

    Serial.begin(115200);
    delay(1000);

    // Analog Hall sensor
    digitalWrite(11, HIGH);
    digitalWrite(10, LOW);
    pinMode(GRIP_PIN, INPUT);

    analogReadResolution(12);
    analogSetPinAttenuation(GRIP_PIN, ADC_11db);

    // --------------------------------------------------
    // SENSOR 1
    // --------------------------------------------------

    Serial.println("# Initializing sensor 1");

    selectI2CBus(SDA_1, SCL_1);
    sensor1.begin();

    Serial.println("# Sensor 1 initialized");

    // --------------------------------------------------
    // SENSOR 2
    // --------------------------------------------------

    Serial.println("# Initializing sensor 2");

    selectI2CBus(SDA_2, SCL_2);
    sensor2.begin();

    Serial.println("# Sensor 2 initialized");

    // --------------------------------------------------
    // SENSOR 3
    // --------------------------------------------------

    Serial.println("# Initializing sensor 3");

    selectI2CBus(SDA_3, SCL_3);
    sensor3.begin();

    Serial.println("# Sensor 3 initialized");

    // --------------------------------------------------
    // CSV METADATA
    // --------------------------------------------------

    Serial.println("# Synchronized magnetic/optical dataset");
    Serial.println("# Magnetic field: mT");
    Serial.println("# Temperature: degC");
    Serial.println("# Time: us");

    Serial.print("# Sampling frequency: ");
    Serial.print(SAMPLE_RATE_HZ);
    Serial.println(" Hz");

    // --------------------------------------------------
    // CSV HEADER
    // --------------------------------------------------

    Serial.println(
        "sample_id,"
        "timestamp_us,"

        "s1_valid,s1_Bx_mT,s1_By_mT,s1_Bz_mT,s1_temp_C,"

        "s2_valid,s2_Bx_mT,s2_By_mT,s2_Bz_mT,s2_temp_C,"

        "s3_valid,s3_Bx_mT,s3_By_mT,s3_Bz_mT,s3_temp_C,"

        "missed_samples,"
        "grip"
    );

    // --------------------------------------------------
    // TIMER INITIALIZATION
    // --------------------------------------------------

    startTimeUs = micros();

    // 80 MHz / 80 = 1 MHz
    sampleTimer = timerBegin(0, 80, true);

    timerAttachInterrupt(
        sampleTimer,
        &onTimer,
        true
    );

    timerAlarmWrite(
        sampleTimer,
        SAMPLE_INTERVAL_US,
        true
    );

    timerAlarmEnable(sampleTimer);

    Serial.println("# Recording started");
}

// ==================================================
// MAIN LOOP
// ==================================================

void loop() {

    if (!sampleRequested) {
        return;
    }

    // --------------------------------------------------
    // CONSUME TIMER REQUEST
    // --------------------------------------------------

    noInterrupts();

    sampleRequested = false;

    uint32_t missed = missedSamples;
    missedSamples = 0;

    interrupts();

    // Timestamp at start of acquisition
    uint32_t timestampUs = micros() - startTimeUs;

    // --------------------------------------------------
    // SENSOR 1
    // --------------------------------------------------

    selectI2CBus(SDA_1, SCL_1);

    mag1.valid = sensor1.getMagneticFieldAndTemperature(
        &mag1.x,
        &mag1.y,
        &mag1.z,
        &mag1.temperature
    );

    // Stuck? Then write the configuration again (bus 1 is still selected)
    if (checkStuck(stuck1, mag1)) {
        restartSensor(sensor1, stuck1, 1, sampleID);
    }

    // --------------------------------------------------
    // SENSOR 2
    // --------------------------------------------------

    selectI2CBus(SDA_2, SCL_2);

    mag2.valid = sensor2.getMagneticFieldAndTemperature(
        &mag2.x,
        &mag2.y,
        &mag2.z,
        &mag2.temperature
    );

    // Stuck? Then write the configuration again (bus 2 is still selected)
    if (checkStuck(stuck2, mag2)) {
        restartSensor(sensor2, stuck2, 2, sampleID);
    }

    // --------------------------------------------------
    // SENSOR 3
    // --------------------------------------------------

    selectI2CBus(SDA_3, SCL_3);

    mag3.valid = sensor3.getMagneticFieldAndTemperature(
        &mag3.x,
        &mag3.y,
        &mag3.z,
        &mag3.temperature
    );

    // Stuck? Then write the configuration again (bus 3 is still selected)
    if (checkStuck(stuck3, mag3)) {
        restartSensor(sensor3, stuck3, 3, sampleID);
    }

    // --------------------------------------------------
    // ANALOG HALL SENSOR
    // --------------------------------------------------

    grip = analogRead(GRIP_PIN);

    // --------------------------------------------------
    // CSV OUTPUT
    // --------------------------------------------------

    Serial.printf(
        "%lu,%lu,"

        "%d,%.5f,%.5f,%.5f,%.3f,"

        "%d,%.5f,%.5f,%.5f,%.3f,"

        "%d,%.5f,%.5f,%.5f,%.3f,"

        "%lu,%u\n",

        (unsigned long)sampleID,
        (unsigned long)timestampUs,

        mag1.valid,
        mag1.x,
        mag1.y,
        mag1.z,
        mag1.temperature,

        mag2.valid,
        mag2.x,
        mag2.y,
        mag2.z,
        mag2.temperature,

        mag3.valid,
        mag3.x,
        mag3.y,
        mag3.z,
        mag3.temperature,

        (unsigned long)missed,
        grip
    );

    sampleID++;
}
