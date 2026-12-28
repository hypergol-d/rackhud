// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <SPI.h>
#include <Adafruit_ST7789.h>
#include "logic.h"

constexpr int LED = 21, SCK_PIN = 9, MOSI_PIN = 10;
constexpr int CS = 13, DC = 12, RST = 11;
constexpr int ENC_A = 38, ENC_B = 39, PUSH = 40, K0 = 41;
Adafruit_ST7789 screen(&SPI, CS, DC, RST);
Encoder knob;
Button push, key;
LineReader serialLine;
portMUX_TYPE knobLock = portMUX_INITIALIZER_UNLOCKED;
int pendingTurns = 0;

int value = 0, color = 0;
int systemsUp = 0, systemsTotal = -1;
uint32_t lastLab = 0, pushAt = 0;
bool stale = false, dirty = true, sentHold = false;

uint8_t readKnob() { return (digitalRead(ENC_A) << 1) | digitalRead(ENC_B); }

// Count edges even while the display is drawing. Don't draw or print here.
void onKnobEdge() {
  portENTER_CRITICAL_ISR(&knobLock);
  pendingTurns += knob.edge(readKnob());
  portEXIT_CRITICAL_ISR(&knobLock);
}

void draw() {
  const uint16_t ink = screen.color565(22, 22, 26);
  const uint16_t paper = screen.color565(243, 241, 236);
  const uint16_t palette[] = {screen.color565(224, 97, 42), ST77XX_CYAN, ST77XX_YELLOW};
  screen.fillScreen(ink);
  screen.setTextColor(paper);
  screen.setTextSize(3);
  screen.setCursor(16, 20);
  screen.print("RackHUD starter");
  screen.setTextColor(palette[color]);
  screen.setTextSize(7);
  screen.setCursor(16, 68);
  screen.print(value);
  screen.setTextColor(paper);
  screen.setTextSize(2);
  screen.setCursor(16, 156);
  if (systemsTotal < 0) screen.print("Waiting for lab data");
  else screen.printf("Systems up: %d/%d%s", systemsUp, systemsTotal, stale ? " (old)" : "");
  screen.setCursor(16, 204);
  screen.print("Press: reset   K0: color");
}

void setup() {
  pinMode(LED, OUTPUT);
  pinMode(ENC_A, INPUT_PULLUP);
  pinMode(ENC_B, INPUT_PULLUP);
  pinMode(PUSH, INPUT_PULLUP);
  pinMode(K0, INPUT_PULLUP);
  knob.begin(readKnob());
  attachInterrupt(ENC_A, onKnobEdge, CHANGE);
  attachInterrupt(ENC_B, onKnobEdge, CHANGE);

  Serial.setRxBufferSize(8192); // A full Pi frame can arrive during a redraw.
  Serial.begin(115200);
  Serial.println(kHello);
  SPI.begin(SCK_PIN, -1, MOSI_PIN, CS);
  screen.init(240, 320);
  screen.invertDisplay(false);
  screen.setRotation(3);
  screen.setTextWrap(false);
}

void loop() {
  const uint32_t now = millis();
  digitalWrite(LED, (now / 500) % 2);

  portENTER_CRITICAL(&knobLock);
  const int turns = pendingTurns;
  pendingTurns = 0;
  portEXIT_CRITICAL(&knobLock);
  if (turns) {
    value = constrain(value + turns, -999, 999);
    Serial.printf("Value: %d\n", value);
    dirty = true;
  }
  if (push.pressed(!digitalRead(PUSH), now)) {
    value = 0;
    pushAt = now;
    sentHold = false;
    Serial.println("Value: 0 (reset)");
    dirty = true;
  }
  if (push.stable && !sentHold && now - pushAt >= 800) {
    Serial.println("EV hold"); // Opens the menu on the 7-inch screen.
    sentHold = true;
  }
  if (key.pressed(!digitalRead(K0), now)) {
    color = (color + 1) % 3;
    Serial.printf("Color: %d\n", color + 1);
    dirty = true;
  }

  while (Serial.available()) {
    const Frame frame = serialLine.feed(Serial.read());
    if (frame.type == Frame::Hello) Serial.println(kHello);
    if (frame.type == Frame::Lab) {
      dirty |= stale || systemsUp != frame.up || systemsTotal != frame.total;
      systemsUp = frame.up;
      systemsTotal = frame.total;
      lastLab = now;
      stale = false;
    }
    if (frame.type == Frame::Error && systemsTotal >= 0 && !stale) {
      stale = dirty = true;
    }
  }
  if (systemsTotal >= 0 && !stale && now - lastLab >= 35000) stale = dirty = true;
  if (dirty) {
    draw();
    dirty = false;
  }
  delay(1);
}
