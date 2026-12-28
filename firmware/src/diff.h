// SPDX-License-Identifier: MIT
#pragma once
#include "canvas.h"
#include <algorithm>
#include <cstring>
namespace rh {
// Compare exact palette indexes. Send horizontally adjacent dirty tiles together.
class Diff {
 public:
  static constexpr int TileW=16, TileH=8;
  template<class Sink> void update(const Canvas& c,Sink send) {
    for(int y=0;y<Height;y+=TileH) {
      int h=std::min(TileH,Height-y);
      for(int x=0;x<Width;) {
        if(valid && equal(c,x,y,h)) { x+=TileW; continue; }
        int start=x;
        do { x+=TileW; } while(x<Width && (!valid || !equal(c,x,y,h)));
        int w=x-start;
        for(int row=y;row<y+h;++row)
          std::memcpy(last+row*Width+start,c.rgb+row*Width+start,w);
        send(start,y,w,h);
      }
    }
    valid=true;
  }
  void reset() { valid=false; }  // Send everything again next time.
 private:
  bool equal(const Canvas& c,int x,int y,int h) const {
    for(int row=y;row<y+h;++row)
      if(std::memcmp(last+row*Width+x,c.rgb+row*Width+x,TileW)) return false;
    return true;
  }
  static_assert(Width%TileW==0,"tile width must divide the canvas");
  bool valid=false;
  uint8_t last[Width*Height];
};
}
