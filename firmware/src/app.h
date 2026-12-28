// SPDX-License-Identifier: MIT
#pragma once
#include "protocol.h"
#include "input.h"
namespace rh {
constexpr uint32_t StaleMs=35000, IdleMs=30000;
enum class Page { Overview, Systems, Guests, Storage, Alerts, End };
constexpr int GuestRows=4, StoreRows=3, AlertRows=3;
class App {
 public:
  using Send=void(*)(void*,const char*);
  App(Send send,void* ctx=nullptr): send(send),ctx(ctx) {}
  void boot();
  void receive(const Frame& f,uint32_t now);
  void input(Event e,uint32_t now);
  void tick(uint32_t now);
  bool setup() const { return forcedQr || showingSetup; }
  bool warning() const;
  int maxOffset(Page p) const;
  bool enabled(Page p) const;
  Page page=Page::Overview;
  int offset=0;
  bool browse=false, stale=false, note=false, dirty=true, hasLab=false;
  bool showingSetup=true, forcedQr=false, explicitSetup=false, urlTooLong=false;
  bool piLeft=true;  // The panel mounts either way up. main.cpp turns the picture and remembers it.
  char url[513]{};
  char l1[65]{}, l2[65]{}, error[101]{};
  Lab lab{};
  uint32_t lastLab=0;
 private:
  void action(const char* line) { send(ctx,line); }
  void home();
  Send send; void* ctx;
  uint32_t lastInput=0, noteAt=0, lastStaleLabel=0;
};
}
