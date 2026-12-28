// SPDX-License-Identifier: MIT
#include "app.h"
#include <string.h>
#ifndef RACKHUD_VERSION
#define RACKHUD_VERSION "dev"
#endif
namespace rh {
void App::boot() { action("HELLO rackhud-panel 1 " RACKHUD_VERSION " status"); }
void App::home() { page=Page::Overview; offset=0; browse=false; dirty=true; }
void App::receive(const Frame& f,uint32_t now) {
  switch(f.type) {
    case Type::Hello: boot(); return;
    case Type::Side: piLeft=f.piLeft; return;
    case Type::Setup:
      explicitSetup=true; showingSetup=true; urlTooLong=f.urlTooLong;
      strcpy(url,f.url); strcpy(l1,f.l1); strcpy(l2,f.l2); error[0]=0; home(); break;
    case Type::Lab:
      if(!hasLab || showingSetup) home();
      dirty=dirty || showingSetup || stale || error[0] || memcmp(&lab,&f.lab,sizeof lab)!=0;
      lab=f.lab; hasLab=true; showingSetup=false; lastLab=now; stale=false; error[0]=0;
      if(!enabled(page)) home();
      if(maxOffset(page)==0) browse=false;
      if(offset>maxOffset(page)) offset=maxOffset(page);
      break;
    case Type::Error:
      strcpy(error,f.msg); dirty=true; break;
  }
}
bool App::enabled(Page p) const {
  switch(p) {
    case Page::Overview: return true;
    case Page::Systems: return lab.nh!=0;
    case Page::Guests: return lab.ng!=0;
    case Page::Storage: return lab.ns!=0;
    case Page::Alerts: return lab.na!=0;
    default: return false;
  }
}
int App::maxOffset(Page p) const {
  int m=0;
  switch(p) {
    case Page::Systems: m=int(lab.nh)-1; break;
    case Page::Guests: m=int(lab.ng)-GuestRows; break;
    case Page::Storage: m=int(lab.ns)-StoreRows; break;
    case Page::Alerts: m=int(lab.na)-AlertRows; break;
    default: break;
  }
  return m>0?m:0;
}
bool App::warning() const {
  return setup() || !hasLab || stale || error[0] || lab.alerts>0 || lab.na ||
    (lab.hosts>0 && lab.hostsUp>=0 && lab.hostsUp<lab.hosts);
}
void App::input(Event e,uint32_t now) {
  if(e==Event::Flip) { piLeft=!piLeft; action(piLeft?"EV side left":"EV side right"); return; }
  lastInput=now; bool dismiss=forcedQr && e!=Event::Qr;
  if(dismiss) { forcedQr=false; home(); }
  switch(e) {
    case Event::Right: case Event::Left: {
      int dir=e==Event::Right?1:-1;
      action(dir>0?"EV knob 1":"EV knob -1");
      if(setup() || dismiss) break;
      if(browse) { int i=offset+dir; if(i>=0 && i<=maxOffset(page)) offset=i; }
      else {
        constexpr int n=int(Page::End); int p=int(page);
        do { p=(p+n+dir)%n; } while(!enabled(Page(p)));
        page=Page(p); offset=0;
      }
      dirty=true; break;
    }
    case Event::Push:
      action("EV push");
      if(!setup() && !dismiss && maxOffset(page)>0) { browse=!browse; dirty=true; }
      break;
    case Event::Hold: action("EV hold"); note=true; noteAt=now; dirty=true; break;
    case Event::Back: action("EV k0"); home(); action("R"); break;
    case Event::Qr: action("EV k0hold"); forcedQr=true; note=false; home(); break;
    case Event::Flip: break;
  }
}
void App::tick(uint32_t now) {
  if(!setup() && (page!=Page::Overview || browse) && now-lastInput>=IdleMs) home();
  if(note && now-noteAt>=3000) { note=false; dirty=true; }
  const uint32_t age=now-lastLab;
  if(hasLab && age>=StaleMs) {
    uint32_t label=age<60000?age/1000:(age/60000)*60;
    if(!stale || label!=lastStaleLabel) dirty=true;
    stale=true; lastStaleLabel=label;
  }
}
}
