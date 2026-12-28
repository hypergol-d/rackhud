// SPDX-License-Identifier: MIT
#pragma once
#include "app.h"
#include "canvas.h"
#include "qrcodegen.h"
namespace rh {
class Ui {
 public:
  void draw(Canvas& c,const App& app,uint32_t now);
  int qrModules() const { return qrcodegen_getSize(qr); }
 private:
  static constexpr int MaxQrVersion=15;
  uint8_t qr[qrcodegen_BUFFER_LEN_FOR_VERSION(MaxQrVersion)]{};
  char encoded[513]{};
  bool fallback=false;
  void setup(Canvas& c,const App& app);
};
}
