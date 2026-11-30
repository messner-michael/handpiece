
#include <Arduino.h>
#include <Wire.h>
#include "TLx493D_inc.hpp"

using namespace ifx::tlx493d;

// ==================================================
// PIN CONFIGURATION
// ==================================================

#define SDA_0 2
#define SCL_0 1

#define SDA_1 12
#define SCL_1 13


// ==================================================
// SAMPLING CONFIGURATION
// ==================================================

#define SAMPLE_RATE_HZ 20
#define SAMPLE_INTERVAL_US (1000000UL / SAMPLE_RATE_HZ)

// ==================================================
// SENSOR OBJECTS
// ==================================================

TLx493D_A1B6 sensor1(Wire,  TLx493D_IIC_ADDR_A0_e);
TLx493D_A1B6 sensor2(Wire1, TLx493D_IIC_ADDR_A0_e);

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

    // Initialize I2C buses
    Wire.begin(SDA_0, SCL_0, 100000);
    Wire1.begin(SDA_1, SCL_1, 100000);

    Serial.println("# Initializing sensors");

    sensor1.begin();
    Serial.println("# Sensor 1 initialized");

    sensor2.begin();
    Serial.println("# Sensor 2 initialized");

    // CSV metadata
    Serial.println("# Format: synchronized magnetic/optical calibration dataset");
    Serial.println("# Magnetic field unit: mT");
    Serial.println("# Temperature unit: degC");
    Serial.println("# Time unit: us");
    Serial.print("# Sampling frequency: ");
    Serial.print(SAMPLE_RATE_HZ);
    Serial.println(" Hz");

    // CSV header
    Serial.println(
        "sample_id,"
        "timestamp_us,"
        "s1_valid,s1_Bx_mT,s1_By_mT,s1_Bz_mT,s1_temp_C,"
        "s2_valid,s2_Bx_mT,s2_By_mT,s2_Bz_mT,s2_temp_C,"
        "missed_samples"

    );

    startTimeUs = micros();

    // Timer: 80 MHz / 80 = 1 MHz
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

    // Consume timer request
    noInterrupts();

    sampleRequested = false;

    uint32_t missed = missedSamples;
    missedSamples = 0;

    interrupts();

    // Timestamp at start of acquisition
    uint32_t timestampUs = micros() - startTimeUs;

    // Read sensor 1
    mag1.valid = sensor1.getMagneticFieldAndTemperature(
        &mag1.x,
        &mag1.y,
        &mag1.z,
        &mag1.temperature
    );

    // Read sensor 2
    mag2.valid = sensor2.getMagneticFieldAndTemperature(
        &mag2.x,
        &mag2.y,
        &mag2.z,
        &mag2.temperature
    );

    // Output synchronized CSV row
    Serial.printf(
        "%lu,%lu,"
        "%d,%.5f,%.5f,%.5f,%.3f,"
        "%d,%.5f,%.5f,%.5f,%.3f,"
        "%lu\n",
        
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

        (unsigned long)missed
    );

    sampleID++;
}
