// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
namespace rh {
enum class Event { Right, Left, Push, Hold, Back, Qr, Flip };
// A full EC11 detent moves two Gray-code edges. Reversed edges cancel bounce.
class Quadrature {
 public:
  void begin(unsigned ab) { state=ab&3; partial=0; }
  template<class Table> inline __attribute__((always_inline)) int change(unsigned ab,const Table& table) {
    unsigned next=ab&3, old=state; state=next;
    if((old^next)==3) { partial=0; return 0; }
    partial+=table[(old<<2)|next];
    if(partial==2 || partial==-2) { int step=partial/2; partial=0; return step; }
    return 0;
  }
  static constexpr int8_t edges[16]={0,-1,1,0,1,0,0,-1,-1,0,0,1,0,1,-1,0};
  int change(unsigned ab) { return change(ab,edges); }
 private:
  unsigned state=0; int partial=0;
};
class Button {
 public:
  void begin(bool pressed,uint32_t now);
  // 0 none, 1 short release, 2 hold (only one event per press).
  int poll(bool pressed,uint32_t now,uint32_t holdMs);
 private:
  uint32_t changed=0, downSince=0;
  bool raw=false, stable=false, armed=true, sent=false;
};
class Controls {
 public:
  void begin(bool pushDown,bool backDown,uint32_t now) { push.begin(pushDown,now); back.begin(backDown,now); }
  template<class Send> void poll(bool pushDown,bool backDown,uint32_t now,Send send) {
    // Knob and K0 held together for 2 s turn the picture over, for units with no data link to the Pi.
    const bool both=pushDown && backDown;
    if(both && !chord) { chord=true; flipped=false; chordAt=now; }
    if(chord) {
      if(!both) chordAt=now;
      else if(!flipped && now-chordAt>=2000) { flipped=true; send(Event::Flip); }
      if(!pushDown && !backDown) { chord=false; begin(false,false,now); }
      return;
    }
    int p=push.poll(pushDown,now,800), k=back.poll(backDown,now,1500);
    if(p) send(p==1?Event::Push:Event::Hold);
    if(k) send(k==1?Event::Back:Event::Qr);
  }
 private:
  Button push,back;
  uint32_t chordAt=0;
  bool chord=false, flipped=false;
};
}
