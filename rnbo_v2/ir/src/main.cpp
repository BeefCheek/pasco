// IR remote -> USB media keys, for an Arduino Leonardo (adapted from sculptures_zoe/IR).
//
//   IR receiver S -> pin 3,  + -> 5V,  - -> GND
//
// To learn a remote: pio device monitor, press each button, copy its command=0x..
// below, then flash again. 0x00 = not used.
#include <Arduino.h>
#include <HID-Project.h>
#include <IRremote.hpp>

constexpr uint8_t IR_PIN = 3;

// Read from pasco's remote (NEC, address 0x0); volume is the same as Zoe's.
constexpr uint8_t CMD_VOL_UP = 0x13;
constexpr uint8_t CMD_VOL_DOWN = 0x14;
constexpr uint8_t CMD_MUTE = 0x15;

constexpr unsigned long MIN_INTERVAL_MS = 120;  // held button: about 8 steps a second
unsigned long lastSendMs = 0;

// A held button sometimes arrives as new presses: mute counts once until it has
// been quiet this long, or the sound would flicker.
constexpr unsigned long MUTE_QUIET_MS = 350;
unsigned long lastMuteMs = 0;

void setup() {
    Serial.begin(115200);
    IrReceiver.begin(IR_PIN, LED_BUILTIN, true);  // the LED blinks on any IR signal
    Consumer.begin();
}

// Never wait for a reader: on the Pi nobody opens the serial port.
bool canPrint() { return Serial && Serial.availableForWrite() > 40; }

void loop() {
    static unsigned long lastIdleMs = 0;
    if (millis() - lastIdleMs >= 5000) {  // at rest a powered receiver holds the pin HIGH
        lastIdleMs = millis();
        if (canPrint()) Serial.println(digitalRead(IR_PIN) ? F("pin HIGH") : F("pin LOW"));
    }
    if (!IrReceiver.decode()) return;
    const auto data = IrReceiver.decodedIRData;
    IrReceiver.resume();

    const bool repeat = data.flags & IRDATA_FLAGS_IS_REPEAT;
    if (canPrint()) {
        Serial.print(F("p="));
        Serial.print(data.protocol);
        Serial.print(F(" a=0x"));
        Serial.print(data.address, HEX);
        Serial.print(F(" command=0x"));
        Serial.print(data.command, HEX);
        Serial.println(repeat ? F(" (held)") : F(""));
    }
    if (data.protocol == UNKNOWN || data.command == 0x00) return;  // noise

    const unsigned long now = millis();
    if (data.command == CMD_MUTE) {
        const bool press = !repeat && now - lastMuteMs >= MUTE_QUIET_MS;
        lastMuteMs = now;
        if (press) Consumer.write(MEDIA_VOLUME_MUTE);
        return;
    }
    if (now - lastSendMs < MIN_INTERVAL_MS) return;
    if (data.command == CMD_VOL_UP) {
        Consumer.write(MEDIA_VOLUME_UP);
    } else if (data.command == CMD_VOL_DOWN) {
        Consumer.write(MEDIA_VOLUME_DOWN);
    } else {
        return;
    }
    lastSendMs = now;
}
