// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
namespace rh {
constexpr int Width=320, Height=240;
enum Color : uint8_t { Bg, Panel, Track, Border, White, Black, Text, Label, Muted, Good, Warn, Bad, Accent, Brand };
enum class Face { Label, Body, Subhead, Head, Mono, Word, Value };
class Canvas {
 public:
  Canvas();
  uint8_t rgb[Width*Height];  // Palette indexes, not RGB332.
  uint16_t palette[86]{};
  void rect(int x,int y,int w,int h,Color c);
  int width(Face font,const char* s) const;
  // Draw at baseline; fit to maxW, with an ellipsis when necessary.
  void text(int x,int baseline,Face font,Color c,Color surface,const char* s,int maxW=Width);
  void wrap(int x,int baseline,Face font,Color c,Color surface,const char* s,int maxW,int rows,int leading);
};
}
