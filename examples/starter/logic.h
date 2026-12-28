// SPDX-License-Identifier: MIT
#pragma once
#include <ArduinoJson.h>
#include <stdint.h>
#include <string.h>

constexpr char kHello[] = "HELLO rackhud-panel 1 0.1.0 starter";

// The EC11 rests at 00 or 11: two valid edges make one detent.
struct Encoder {
  uint8_t previous = 0;
  int8_t partial = 0;
  void begin(uint8_t ab) { previous = ab; partial = 0; }
  int edge(uint8_t ab) {
    constexpr int8_t step[] = {0, -1, 1, 0, 1, 0, 0, -1,
                                -1, 0, 0, 1, 0, 1, -1, 0};
    if ((previous ^ ab) == 3) partial = 0; // Missed edge: don't invent a turn.
    partial += step[(previous << 2) | ab];
    previous = ab;
    if (partial == 2 || partial == -2) {
      const int detent = partial / 2;
      partial = 0;
      return detent;
    }
    return 0;
  }
};

struct Button {
  bool raw = false, stable = false;
  uint32_t changedAt = 0;
  bool pressed(bool down, uint32_t now) {
    if (down != raw) { raw = down; changedAt = now; }
    if (raw == stable || now - changedAt < 25) return false;
    stable = raw;
    return stable;
  }
};

struct Frame {
  enum Type { None, Hello, Lab, Error } type;
  int up, total;
};

// Keep the UART reader non-blocking and discard oversize lines in full.
class LineReader {
  char line[6144];
  size_t length = 0;
  bool discard = false;
 public:
  Frame feed(char c) {
    if (c == '\r') return {Frame::None, 0, 0};
    if (c != '\n') {
      if (c < 32 || c > 126 || length == sizeof(line) - 1) discard = true;
      if (!discard) line[length++] = c;
      return {Frame::None, 0, 0};
    }
    const bool valid = !discard && length != 0;
    line[length] = '\0';
    length = 0;
    discard = false;
    if (valid) {
      JsonDocument filter, doc;
      filter["t"] = true;
      filter["sum"] = true; // Skip the large per-system arrays.
      if (!deserializeJson(doc, static_cast<const char*>(line),
                           DeserializationOption::Filter(filter))) {
        const char* type = doc["t"] | "";
        if (!strcmp(type, "hello")) return {Frame::Hello, 0, 0};
        if (!strcmp(type, "err")) return {Frame::Error, 0, 0};
        const JsonArrayConst sum = doc["sum"].as<JsonArrayConst>();
        if (!strcmp(type, "lab") && sum[0].is<int>() && sum[1].is<int>()) {
          const int up = sum[0], total = sum[1];
          if (up >= 0 && total >= up) return {Frame::Lab, up, total};
        }
      }
    }
    return {Frame::None, 0, 0};
  }
};
