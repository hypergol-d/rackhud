#include "app.h"
#include "input.h"
#include <cassert>
#include <string>
#include <vector>
using namespace rh;
int main() {
  std::vector<std::string> tx;
  App app([](void* ctx,const char* s){static_cast<decltype(tx)*>(ctx)->emplace_back(s);}, &tx);
  Controls c; c.begin(true,true,0); app.boot();
  assert(tx.size()==1 && tx.back().find("HELLO rackhud-panel 1 ")==0 && app.setup());
  auto poll=[&](bool p,bool k,uint32_t t){ c.poll(p,k,t,[&](Event e){app.input(e,t);}); };
  poll(true,true,2000); poll(false,false,2001); poll(false,false,2026); assert(tx.size()==1);
  Frame f{}; f.type=Type::Lab; f.lab.nh=12; f.lab.ng=40; app.receive(f,3000);
  assert(app.page==Page::Overview && !app.setup());
  app.input(Event::Right,3099); assert(app.page==Page::Systems && tx.back()=="EV knob 1");
  poll(true,false,3100); poll(false,false,3110); poll(false,false,3140); assert(!app.browse);
  poll(true,false,3150); poll(true,false,3175); poll(false,false,3210); poll(false,false,3235);
  assert(app.browse && tx.back()=="EV push");
  for(int i=0;i<18;++i) app.input(Event::Right,3300+i);
  assert(app.offset==11); app.tick(33316); assert(app.browse); app.tick(33317); assert(app.page==Page::Overview && !app.browse);
  app.input(Event::Left,33318); assert(app.page==Page::Guests);
  poll(true,false,34000); poll(true,false,34025); poll(true,false,34799); assert(tx.back()=="EV knob -1");
  poll(true,false,34800); assert(tx.back()=="EV hold" && app.note); size_t sent=tx.size();
  poll(true,false,35000); poll(false,false,35010); poll(false,false,35035); assert(tx.size()==sent);
  poll(false,true,35040); poll(false,true,35065); poll(false,true,36539); assert(!app.setup());
  poll(false,true,36540); assert(app.setup() && tx.back()=="EV k0hold");
  app.receive(f,36600); assert(app.setup());
  app.input(Event::Right,36601); assert(!app.setup() && app.page==Page::Overview);
  poll(false,false,36610); poll(false,false,36635); assert(tx.back()=="EV knob 1");
  poll(false,true,36640); poll(false,true,36665); poll(false,false,36810); poll(false,false,36835);
  assert(tx.back()=="R" && tx[tx.size()-2]=="EV k0");
  app.tick(71599); assert(!app.stale); app.tick(71600); assert(app.stale && app.lab.ng==40);
  f.type=Type::Hello; app.receive(f,72000); assert(app.stale);
  f.type=Type::Lab; f.lab.nh=1; f.lab.ng=0; app.receive(f,72001); assert(!app.stale);
  app.input(Event::Left,72002); assert(app.page==Page::Systems); app.input(Event::Push,72003); assert(!app.browse);
  // Both buttons: one flip after 2 s and nothing else, whichever goes down or up first.
  sent=tx.size(); assert(app.piLeft); app.piLeft=false;
  poll(true,false,80000); poll(true,false,80030); poll(true,true,80100); poll(true,true,82099); assert(tx.size()==sent);
  poll(true,true,82100); assert(tx.back()=="EV side left" && app.piLeft && tx.size()==sent+1);
  poll(true,true,86000); poll(false,true,86010); poll(false,true,88000); poll(false,false,88010); poll(false,false,88040);
  assert(tx.size()==sent+1 && !app.setup());
  poll(true,true,89000); poll(true,true,90000); poll(false,false,90010); poll(false,false,90040); assert(tx.size()==sent+1);
  f.type=Type::Side; f.piLeft=false; app.receive(f,90050); assert(!app.piLeft && tx.size()==sent+1);
  poll(true,false,91000); poll(true,false,91030); poll(false,false,91100); poll(false,false,91130); assert(tx.back()=="EV push");
  Quadrature q; q.begin(3);
  assert(!q.change(2) && !q.change(3) && !q.change(1) && q.change(0)==1);
  assert(!q.change(1) && q.change(3)==-1);
  Button rollover; rollover.begin(false,UINT32_MAX-50);
  assert(!rollover.poll(true,UINT32_MAX-20,800)); assert(!rollover.poll(true,4,800)); assert(rollover.poll(true,779,800)==2);
}
