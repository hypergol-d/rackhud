#include "app.h"
#include "canvas.h"
#include "diff.h"
#include "ui.h"
#include <png.h>
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>
using namespace rh;
static std::string dir;
static Canvas canvas;
static Ui ui;
static Diff diff;
static Wire wire;
static Frame frame;
static uint32_t now=0;
static App app([](void*,const char*){});
static void rx(const std::string& json) {
  int n=0; for(unsigned char c:json+"\n") if(wire.byte(c,frame)) { app.receive(frame,now); ++n; }
  assert(n==1);
}
static void shot(const char* f) {
  ui.draw(canvas,app,now);
  std::vector<unsigned char> rgb(Width*Height*3);
  for(int i=0;i<Width*Height;++i) {
    auto c=canvas.rgb[i]; const uint16_t p=canvas.palette[c];
    rgb[i*3]=((p>>11)&31)*255/31;
    rgb[i*3+1]=((p>>5)&63)*255/63;
    rgb[i*3+2]=(p&31)*255/31;
  }
  png_image im{}; im.version=PNG_IMAGE_VERSION; im.width=Width; im.height=Height; im.format=PNG_FORMAT_RGB;
  if(!png_image_write_to_file(&im,(dir+"/"+f+".png").c_str(),0,rgb.data(),0,nullptr)) {
    std::fprintf(stderr,"PNG %s: %s\n",f,im.message); std::exit(1);
  }
}
static void key(Event e) { ++now; app.input(e,now); }
static std::string large() {
  std::string data=R"({"t":"lab","sum":[10,12,34,40,8],"h":[["home-proxmox-primary","x",2,833,24122,32768,691201,56,12,16])";
  for(int i=1;i<12;++i) data+=",[\""+std::string(i==11?"rackhud":"edge-node-")+std::to_string(i)+"\",\""+(i==11?"r":"l")+"\","+std::to_string(i==3?0:1)+",-1,-1,-1,-1,-1,-1,-1]";
  data+=R"(],"g":[)";
  for(int i=0;i<40;++i) data+=(i?std::string(","):"")+"[\""+(i==0?std::string("home-assistant-main"):"container-"+std::to_string(i))+"\","+std::to_string(i/4)+","+std::to_string(i%4)+",\""+(i==0?"v":"c")+"\"]";
  data+=R"(],"s":[["tank-archive-primary",0,2,1912832,2097152],["nvme",0,1,72000,476837],["remote-backup",1,0,-1,-1])";
  for(int i=3;i<16;++i) data+=",[\"disk-"+std::to_string(i)+"\",2,3,40,80]";
  data+=R"(],"a":[[2,"Backup failed: home-proxmox-primary unreachable"],[1,"Tank archive is 91% full"],[1,"Temperature warning on edge-node-11"])";
  for(int i=3;i<8;++i) data+=",[1,\"Check warning "+std::to_string(i)+"\"]";
  return data+"]}";
}
int main(int argc,char** argv) {
  if(argc==2 && std::string(argv[1])=="--check-pi-frame") {
    std::string json;
    assert(std::getline(std::cin,json)); rx(json);
    assert(app.lab.nh==1 && app.lab.h[0].temp==48.5 && app.lab.h[0].cpu==70 && app.lab.h[0].memUsed==1000);
    assert(std::getline(std::cin,json)); rx(json);
    assert(app.lab.h[0].temp==-1);
    assert(!std::getline(std::cin,json));
    return 0;
  }
  assert(argc==2); dir=argv[1]; app.boot();
  shot("setup"); assert(ui.qrModules()==25 && canvas.width(Face::Subhead,"RackHUD")<=98);
  int pixels=0;
  diff.update(canvas,[&](int,int,int w,int h){pixels+=w*h;}); assert(pixels==Width*Height);
  diff.update(canvas,[&](int,int,int,int){assert(false);});
  canvas.rgb[9*Width+20]=Brand;
  int writes=0;
  diff.update(canvas,[&](int x,int y,int w,int h){++writes; assert(x==16 && y==8 && w==16 && h==8);});
  assert(writes==1);
  diff.update(canvas,[&](int,int,int,int){assert(false);});
  rx("{\"t\":\"setup\",\"url\":\"https://example.org/"+std::string(600,'x')+"\",\"l1\":\"a\",\"l2\":\"b\"}");
  shot("setup-fallback"); assert(ui.qrModules()==25);
  rx(R"({"t":"err","msg":"No data yet"})"); shot("error-before-data");
  rx(R"({"t":"setup","url":"https://example.org/rackhud?pin=42&mode=panel","l1":"Setting up","l2":"Follow the 7-inch screen"})"); shot("setup-pi");
  now=5000;
  rx(R"({"t":"lab","sum":[1,1,0,0,0],"h":[["rackhud","r",1,70,1093,7812,90500,49,-1,-1]],"g":[],"s":[],"a":[]})"); shot("overview-pi");
  key(Event::Right); shot("systems-pi"); key(Event::Right); assert(app.page==Page::Overview);
  rx(large()); assert(app.lab.nh==12 && app.lab.ng==40 && app.lab.ns==16 && app.lab.na==8); shot("overview-alerts");
  key(Event::Right); shot("systems"); key(Event::Push); for(int i=0;i<11;++i) key(Event::Right); shot("systems-missing");
  key(Event::Push); key(Event::Right); shot("guests"); key(Event::Push); for(int i=0;i<36;++i) key(Event::Right); shot("guests-end");
  key(Event::Push); key(Event::Right); shot("storage");
  key(Event::Push); for(int i=0;i<13;++i) key(Event::Right); shot("storage-end");
  key(Event::Push); key(Event::Right); shot("alerts");
  key(Event::Push); for(int i=0;i<5;++i) key(Event::Right); shot("alerts-end");
  key(Event::Push); key(Event::Hold); shot("menu-note");
  key(Event::Back); now=app.lastLab+35000; app.tick(now); shot("stale-35s"); now=app.lastLab+120000; app.tick(now); shot("stale-2min");
  rx(R"({"t":"err","msg":"Monitoring unavailable; check the 7-inch screen"})"); shot("error-after-data");
  key(Event::Qr); shot("qr-recall"); key(Event::Right); assert(!app.setup());
  return 0;
}
