// SPDX-License-Identifier: MIT
#include <Arduino.h>
#include <Adafruit_ST7789.h>
#include <Preferences.h>
#include <SPI.h>
#include <esp_task_wdt.h>
#include <soc/gpio_reg.h>
#include <soc/soc.h>
#include "app.h"
#include "canvas.h"
#include "diff.h"
#include "ui.h"

#if defined(BOARD_HAS_PSRAM) || ARDUINO_USB_CDC_ON_BOOT
#error RackHUD needs UART0 and no PSRAM
#endif

namespace {
using namespace rh;
constexpr int Led=21, Sck=9, Mosi=10, Cs=13, Dc=12, Rst=11;
constexpr int EncA=38, EncB=39, Push=40, K0=41;
constexpr uint32_t SpiHz=32000000; // Same ST77xx default rate as the bench firmware.
Adafruit_ST7789 tft(&SPI,Cs,Dc,Rst);
Canvas canvas;
Diff diff;
Ui ui;
rh::Wire wire;
Frame parsed;
Controls controls;
App app([](void*,const char* s){ Serial.print(s); Serial.write('\n'); });
uint16_t stripe[Width*Diff::TileH];
Quadrature encoder;
DRAM_ATTR const int8_t table[16]={0,-1,1,0,1,0,0,-1,-1,0,0,1,0,1,-1,0};
portMUX_TYPE mux=portMUX_INITIALIZER_UNLOCKED;
constexpr unsigned QueueMask=127;
volatile unsigned head=0, tail=0;
volatile int8_t steps[QueueMask+1];
inline __attribute__((always_inline)) unsigned readAB() {
  uint32_t levels=REG_READ(GPIO_IN1_REG);
  return (((levels>>(EncA-32))&1)<<1) | ((levels>>(EncB-32))&1);
}
void IRAM_ATTR onEncoder() {
  portENTER_CRITICAL_ISR(&mux);
  int step=encoder.change(readAB(),table);
  if(step) {
    const unsigned next=(head+1)&QueueMask;
    if(next!=tail) { steps[head]=step; head=next; }
  }
  portEXIT_CRITICAL_ISR(&mux);
}
int takeStep() {
  int d=0;
  portENTER_CRITICAL(&mux);
  if(tail!=head) { d=steps[tail]; tail=(tail+1)&QueueMask; }
  portEXIT_CRITICAL(&mux);
  return d;
}
Preferences prefs;
bool shownLeft=false;
void orient(bool piLeft) {
  shownLeft=piLeft;
  tft.setRotation(piLeft?1:3);
  diff.reset();
}
void present(uint32_t now) {
  ui.draw(canvas,app,now);
  bool active=false;
  diff.update(canvas,[&](int x,int y,int w,int h) {
    if(!active) { tft.startWrite(); active=true; }
    for(int j=0;j<h;++j) for(int i=0;i<w;++i) stripe[j*w+i]=canvas.palette[canvas.rgb[(y+j)*Width+x+i]];
    tft.setAddrWindow(x,y,w,h);
    tft.writePixels(stripe,w*h);
  });
  if(active) tft.endWrite();
  app.dirty=false;
}
}
void setup() {
  pinMode(Led,OUTPUT); digitalWrite(Led,LOW);
  for(int pin:{EncA,EncB,Push,K0}) pinMode(pin,INPUT_PULLUP);
  controls.begin(!digitalRead(Push),!digitalRead(K0),millis());
  encoder.begin(readAB());
  attachInterrupt(EncA,onEncoder,CHANGE); attachInterrupt(EncB,onEncoder,CHANGE);
  Serial.setRxBufferSize(8192);
  Serial.begin(115200,SERIAL_8N1);
  SPI.begin(Sck,-1,Mosi,Cs);
  tft.init(240,320);
  tft.invertDisplay(false);
  prefs.begin("rackhud");
  app.piLeft=prefs.getBool("piLeft",true);
  orient(app.piLeft);
  tft.setSPISpeed(SpiHz);
  present(millis());  // Always paint the guide before handshaking with the Pi.
  const esp_task_wdt_config_t watchdog{5000,(1u<<portNUM_PROCESSORS)-1,true};
  if(esp_task_wdt_reconfigure(&watchdog)==ESP_ERR_INVALID_STATE) esp_task_wdt_init(&watchdog);
  enableLoopWDT();
  app.boot();
}
void loop() {
  uint32_t now=millis();
  for(unsigned i=0;i<8192 && Serial.available();++i) {
    int c=Serial.read(); if(c>=0 && wire.byte(uint8_t(c),parsed)) app.receive(parsed,now);
  }
  while(int step=takeStep()) app.input(step>0?Event::Right:Event::Left,now);
  controls.poll(!digitalRead(Push),!digitalRead(K0),now,[&](Event e){ app.input(e,now); });
  app.tick(now);
  if(app.piLeft!=shownLeft) { orient(app.piLeft); prefs.putBool("piLeft",app.piLeft); app.dirty=true; }
  if(app.dirty) present(now);
  digitalWrite(Led,now%(app.warning()?550u:2400u)<48u?HIGH:LOW);
  delay(1);
}
