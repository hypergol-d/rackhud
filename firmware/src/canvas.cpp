// SPDX-License-Identifier: MIT
#include "canvas.h"
#include <algorithm>
#include <cstring>
namespace rh {
namespace {
struct Glyph { uint16_t offset; uint8_t w,h; int8_t left,top,advance; };
struct Font { const Glyph* g; const uint8_t* data; };
#include "fonts.inc"
const Font& face(Face f) {
  switch(f) { case Face::Head:return head; case Face::Subhead:return subhead; case Face::Body:return body; case Face::Mono:return mono;
    case Face::Word:return word; case Face::Value:return value; default:return label; }
}
const Glyph& glyph(const Font& f,unsigned char c) { return f.g[(c>=32&&c<=126?c:'?')-32]; }
constexpr unsigned colors[]={0x16161a,0x232328,0x333339,0x414149,0xffffff,0x000000,
                             0xf3f1ec,0xc3c1c9,0x92929e,0x79d6a3,0xffce78,0xff8983,0xff9d67,0xe0612a};
constexpr uint8_t blendIndex(Color c,Color surface,unsigned q) { return 14+(surface*8+(c-Text))*3+q-1; }
uint16_t rgb565(unsigned c) { return ((c>>8)&0xf800)|((c>>5)&0x07e0)|((c>>3)&0x001f); }
unsigned blend(unsigned fg,unsigned bg,unsigned q) {
  unsigned out=0;
  for(unsigned shift=0;shift<24;shift+=8) out|=((((fg>>shift)&255)*q+((bg>>shift)&255)*(3-q)+1)/3)<<shift;
  return out;
}
}
Canvas::Canvas() {
  for(unsigned i=0;i<sizeof colors/sizeof *colors;++i) palette[i]=rgb565(colors[i]);
  for(unsigned s=Bg;s<=Track;++s) for(unsigned f=Text;f<=Brand;++f) for(unsigned a=1;a<=3;++a)
    palette[blendIndex(Color(f),Color(s),a)]=rgb565(blend(colors[f],colors[s],a));
}
void Canvas::rect(int x,int y,int w,int h,Color c) {
  const int end=std::min(Width,x+w), bottom=std::min(Height,y+h);
  x=std::max(0,x); y=std::max(0,y);
  if(end<=x) return;
  for(;y<bottom;++y) std::memset(rgb+y*Width+x,c,end-x);
}
int Canvas::width(Face font,const char* s) const {
  const auto& f=face(font); int w=0;
  for(;*s;++s) w+=glyph(f,*s).advance;
  return w;
}
void Canvas::text(int x,int b,Face font,Color c,Color surface,const char* s,int maxW) {
  const auto& f=face(font);
  const int end=x+maxW;
  bool clipped=width(font,s)>maxW;
  int room=maxW-(clipped?width(font,"..."):0);
  auto one=[&](char ch) {
    const auto& g=glyph(f,ch);
    for(int y=0;y<g.h;++y) {
      int yy=b-g.top+y;
      if(yy<0 || yy>=Height) continue;
      for(int xx=0;xx<g.w;++xx) {
        int dx=x+g.left+xx;
        if(dx<0 || dx>=Width || dx>=end) continue;
        int n=y*g.w+xx;
        unsigned q=(f.data[g.offset+n/4]>>(6-2*(n%4)))&3;
        if(q) rgb[yy*Width+dx]=blendIndex(c,surface,q);
      }
    }
    x+=g.advance;
  };
  for(;*s;++s) { int a=glyph(f,*s).advance; if(a>room) break; one(*s); room-=a; }
  if(clipped && maxW>=width(font,"...")) for(int i=0;i<3;++i) one('.');
}
void Canvas::wrap(int x,int b,Face font,Color c,Color surface,const char* s,int maxW,int rows,int leading) {
  const auto& f=face(font);
  for(int row=0;row<rows && *s;++row,b+=leading) {
    if(row==rows-1) { text(x,b,font,c,surface,s,maxW); break; }
    int n=0,w=0,cut=-1; char line[128];
    for(;s[n] && n<int(sizeof(line))-1;++n) {
      int a=glyph(f,s[n]).advance; if(w+a>maxW) break;
      w+=a; if(s[n]==' ') cut=n;
    }
    if(!n) break;
    if(s[n] && s[n]!=' ' && cut>0) n=cut;
    std::memcpy(line,s,n); line[n]=0; text(x,b,font,c,surface,line,maxW);
    s+=n; while(*s==' ') ++s;
  }
}
}
