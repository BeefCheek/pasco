#include <Arduino.h>
#include <Wire.h>
#include <AT42QT2120.h>
#include "USB.h"
#include <SimpleKalmanFilter.h>
#include <driver/i2s.h>
#include <M16.h>
#include <Osc.h>

// #define MUTE
#define LED 48

// ATQ touch sensor
#define ATQ_CHANGE 12
#define ATQ_RST 13
#define ATQ_SDA 15
#define ATQ_SCL 14

volatile bool touchedDetected = false;

const int RESET_DELAY = 2000;
const int CALIBRATION_LOOP_DELAY = 50;
const uint32_t IDLE_RECALIBRATION_INTERVAL = 30000; // ms the key must stay idle before recalibration
const int16_t IDLE_THRESHOLD = 8; // deviation band considered as idle
const int16_t ACTIVE_THRESHOLD = 50; // deviation considered an active touch
// Stuck (latched) key recovery.
// A key is checked in windows of STUCK_TIMEOUT ms while it stays active. If, over a
// whole window, it moved less than MOTION_ACCUM_THRESHOLD in total and sits at least
// STUCK_RECENTER_THRESHOLD away from its baseline, it is treated as latched and
// recentred. Motion is counted per window, not since the touch began: the ramp that
// brings any key (hand or latch) above the threshold must not make it "legitimate"
// forever, or a latched key would never recover. Presses under
// STUCK_RECENTER_THRESHOLD are never recentred.
const uint32_t STUCK_TIMEOUT = 2000; // ms, length of one stillness window
const uint16_t MOTION_ACCUM_THRESHOLD = 20; // total change in one window that counts as moving
const uint16_t STUCK_RECENTER_THRESHOLD = 200; // minimum deviation before a still key is recentred
const uint32_t SENSOR_CALIBRATION_TIMEOUT = 5000; // ms before giving up waiting for the AT42QT2120

AT42QT2120 touch_sensor(Wire,ATQ_CHANGE);

#define KALMAN_ARGS {35.0f, 20.0f, 0.08f}
SimpleKalmanFilter kalman[12] = {
  KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS,
  KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS, KALMAN_ARGS,
};

struct oversample{
  uint8_t pulse;
  uint8_t scale;
};
struct oversample oversamples[12];

uint8_t overSampleConfIndex = 2;

int16_t values[12] = {0};
int16_t baseValues[12] = {0};
int16_t averagedValues[12] = {0};
int16_t maxValues[12] = {0};

uint32_t keyIdleSince[12] = {0};
int16_t calibrationValues[12] = {0};
int16_t lastAveragedValues[12] = {0};
uint32_t stillWindowStart[12] = {0}; // 0 = key not active, no window running
uint16_t windowMotion[12] = {0};     // total change since stillWindowStart (saturates)
// pdm mic

#define I2S_SAMPLE_RATE   (16000) // Sample rate
#define I2S_BUFFER_SIZE   (512) // Buffer size


// M16
int16_t waveTable[TABLE_SIZE]; // empty wavetable
Osc aOsc1(waveTable);
int16_t vol = 1000; // 0 - 1024, 10 bit
unsigned long msNow = millis();
unsigned long pitchTime = msNow;

void scanI2c() {

  for (uint8_t addr = 0; addr<=127; addr++) {
    Serial.print("scanning "); Serial.println(addr);
    Wire.beginTransmission(addr);
    if (!Wire.endTransmission()) {
      Serial.print("Found I2C 0x");  Serial.println(addr,HEX);
    }
  }
  
  Serial.println("\ndone");
}

void sensorTouchedCB() {
  touchedDetected = true;
  //Serial.println("touched");
}

void setupM16() {
  Osc::sinGen(waveTable); // fill the wavetable
  aOsc1.setPitch(69);
  seti2sPins(16, 17, 18, -1); // bck, ws, data_out, data_in // change ESP32 defaults
  audioStart();
}
void setupSensor() {
  
  oversamples[0].pulse = 0x0;
  oversamples[0].scale = 0x00;

  oversamples[1].pulse = 0x2;
  oversamples[1].scale = 0x01;

  oversamples[2].pulse = 0x4;
  oversamples[2].scale = 0x02;

  oversamples[3].pulse = 0x6;
  oversamples[3].scale = 0x03;

  oversamples[4].pulse = 0x8;
  oversamples[4].scale = 0x04;
  
  oversamples[5].pulse = 0x0A;
  oversamples[5].scale = 0x05;

  oversamples[6].pulse = 0x0C;
  oversamples[6].scale = 0x06;

  oversamples[7].pulse = 0x0E;
  oversamples[7].scale = 0x07;

  touch_sensor.reset();
  delay(RESET_DELAY);
  
  AT42QT2120::KeyPulseScale key_pulse_scale;

  key_pulse_scale.pulse = oversamples[overSampleConfIndex].pulse;
  key_pulse_scale.scale = oversamples[overSampleConfIndex].scale;

  for (int i = 0; i<12; i++) {
    touch_sensor.setKeyPulseScale(i, key_pulse_scale);
  }
   touch_sensor.setChargeDuration(1);
  touch_sensor.triggerCalibration();
  delay(CALIBRATION_LOOP_DELAY);

  // Bounded wait: with the sensor missing or the I2C bus down, calibrating() may
  // never clear, and the board would hang here without a word.
  uint32_t calibrationStart = millis();
  while (touch_sensor.calibrating()){
    if (millis() - calibrationStart >= SENSOR_CALIBRATION_TIMEOUT) {
      Serial.println("[error] AT42QT2120 still calibrating after timeout: check the sensor and I2C wiring");
      break;
    }
    Serial.println("calibrating...");
    delay(CALIBRATION_LOOP_DELAY);
  }

  touch_sensor.attachChangeCallback(sensorTouchedCB);
}

void setupMic() {
  // Configure I2S
    i2s_config_t i2s_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX | I2S_MODE_PDM),
        .sample_rate = I2S_SAMPLE_RATE,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format = I2S_CHANNEL_FMT_ONLY_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1, // high interrupt priority
        .dma_buf_count = 2,
        .dma_buf_len = I2S_BUFFER_SIZE,
        .use_apll = false,
    };

    // Install I2S driver
    i2s_driver_install(I2S_NUM_0, &i2s_config, 0, NULL);

    // Set up the I2S pin configuration
    i2s_pin_config_t pin_config = {
        .bck_io_num = I2S_PIN_NO_CHANGE, // Bit Clock Pin
        .ws_io_num = 10,  // Word Select Pin
        .data_out_num = I2S_PIN_NO_CHANGE,
        .data_in_num = 11, // Data Input Pin
    };

    i2s_set_pin(I2S_NUM_0, &pin_config);
}

// M16
/* The audioUpdate function is required in all M16 programs 
* to specify the audio sample values to be played.
* Always finish with i2s_write_samples()
*/
void audioUpdate() {
  int16_t leftVal = (aOsc1.next() * vol)>>10;
  int16_t rightVal = leftVal;
  i2s_write_samples(leftVal, rightVal);
}

void setup() {
  pinMode(LED, OUTPUT);

  pinMode(ATQ_RST, OUTPUT);
  digitalWrite(ATQ_RST, HIGH);

  Serial.begin(115200);



  //setupM16();
   
  bool b = Wire.begin(ATQ_SDA, ATQ_SCL, 400000UL);

  delay(5000);
  if (!b) {
    Serial.println("Error initializing Wire");
  } else {
    Serial.println("Wire initialized");
  } 
  Wire.setTimeout(10);
 // scanI2c();
  
 
   setupSensor();

  for (int x = 0; x<100; x++) {
    for (int i = 0; i<12; i++) {
      values[i] = touch_sensor.getKeySignal(i);
      calibrationValues[i] = kalman[i].updateEstimate(values[i]);
    }
    delay(10);
  }

  uint32_t startIdle = millis();
  for (int i = 0; i < 12; i++) {
    keyIdleSince[i] = startIdle;
    lastAveragedValues[i] = calibrationValues[i];
  }
  
 
  
  // setupMic();

}

void loop() {
  uint32_t now = millis();
  uint16_t stuckKeys = 0; // keys recentred in this loop, one bit per key
  //digitalWrite(LED, !digitalRead(LED));
  digitalWrite(LED, millis()%1000 < 500);

  msNow = millis();

  // if (msNow - pitchTime > 10 || msNow - pitchTime < 0) {
  //   pitchTime = msNow;
  //   int pitch = random(24) + 58;
  //  // Serial.println(pitch);
  //   aOsc1.setPitch(pitch);
  // }



  for (int i = 0; i<12; i++) {
    values[i] = touch_sensor.getKeySignal(i);
    averagedValues[i] =  kalman[i].updateEstimate(values[i]);
    int16_t value = averagedValues[i] - calibrationValues[i];
    int16_t change = abs(averagedValues[i] - lastAveragedValues[i]);

    bool idle = abs(value) <= IDLE_THRESHOLD;
    if (idle) {
      if (keyIdleSince[i] == 0) {
        keyIdleSince[i] = now;
      } else if (now - keyIdleSince[i] >= IDLE_RECALIBRATION_INTERVAL) {
        calibrationValues[i] = averagedValues[i];
        keyIdleSince[i] = now;
      }
    } else {
      keyIdleSince[i] = 0;
    }

    bool active = abs(value) >= ACTIVE_THRESHOLD;
    if (!active) {
      stillWindowStart[i] = 0;
      windowMotion[i] = 0;
    } else {
      if (stillWindowStart[i] == 0) {
        stillWindowStart[i] = now ? now : 1; // 0 means "no window"
        windowMotion[i] = 0;
      }
      uint32_t accum = (uint32_t)windowMotion[i] + (uint32_t)change;
      windowMotion[i] = (accum > UINT16_MAX) ? UINT16_MAX : (uint16_t)accum;

      if (now - stillWindowStart[i] >= STUCK_TIMEOUT) {
        if (abs(value) >= STUCK_RECENTER_THRESHOLD && windowMotion[i] < MOTION_ACCUM_THRESHOLD) {
          calibrationValues[i] = averagedValues[i];
          value = 0;
          keyIdleSince[i] = now;
          // Logged on its own line after this row, so data rows keep 12 columns.
          stuckKeys |= (1 << i);
        }
        stillWindowStart[i] = now ? now : 1; // next window
        windowMotion[i] = 0;
      }
    }

    lastAveragedValues[i] = averagedValues[i];

    // Every row must carry exactly 12 values: the hosts read columns by position.
    Serial.print(value);
    Serial.print('\t');
  }

 
  Serial.println();
  for (int i = 0; i < 12; i++) {
    if (stuckKeys & (1 << i)) {
      Serial.print("[stuck] key ");
      Serial.println(i);
    }
  }
  delay(10);
  

// Microphone reading
/* 

int16_t buffer[I2S_BUFFER_SIZE];
size_t bytes_read;

// Read data from the microphone
i2s_read(I2S_NUM_0, &buffer, sizeof(buffer), &bytes_read, portMAX_DELAY);

// Process the audio data
for (int i = 0; i < bytes_read / sizeof(int16_t); i++) {
    Serial.println(buffer[i]);
}
*/


 
}
