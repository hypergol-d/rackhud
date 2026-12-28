#include "protocol.h"
#include <cassert>
#include <random>
#include <string>
using namespace rh;
static Wire wire;
static Frame frame;
static int feed(const std::string& s) {
  int n=0; for(unsigned char c:s) if(wire.byte(c,frame)) ++n; return n;
}
int main() {
  const std::string lab=R"({"t":"lab","sum":[1,1,0,1,0],"h":[["rackhud","r",1,75,100,200,-1,-1,0,1]],"g":[["guest",0,0,"c"]],"s":[],"a":[]})";
  assert(feed("{\"t\":\"hello\"}\r\n")==1 && frame.type==Type::Hello);
  assert(feed(lab+"\n")==1 && frame.lab.nh==1 && frame.lab.h[0].temp==-1 && frame.lab.ng==1);
  std::string dec=lab;
  dec.replace(dec.find("-1,-1"),5,"-1,48.5");
  assert(feed(dec+"\n")==1 && frame.lab.h[0].temp==48.5);
  dec=lab;
  dec.replace(dec.find("-1,-1"),5,"-1,-1.0");
  assert(feed(dec+"\n")==1 && frame.lab.h[0].temp==-1);
  assert(feed(R"({"t":"setup","url":"https:\/\/example.org\/abc","l1":"From Pi","l2":"Check the screen"})" "\n")==1);
  assert(std::string(frame.url)=="https://example.org/abc" && !frame.urlTooLong);
  assert(feed("{\"t\":\"setup\",\"url\":\"https://example.org/"+std::string(600,'x')+"\",\"l1\":\"a\",\"l2\":\"b\"}\n")==1);
  assert(frame.urlTooLong && !frame.url[0]);
  assert(feed(lab+std::string(6143-lab.size(),' ')+"\n")==1 && frame.lab.ng==1);
  assert(feed(R"({"t":"side","pi":"left"})" "\n")==1 && frame.type==Type::Side && frame.piLeft);
  assert(feed(R"({"t":"side","pi":"right"})" "\n")==1 && !frame.piLeft);
  for(const char* bad:{R"({"t":"side"})",R"({"t":"side","pi":"up"})",R"({"t":"side","pi":1})",R"({"t":"side","pi":"leftwards"})"}) assert(feed(std::string(bad)+"\n")==0);
  const std::string hello="{\"t\":\"hello\"}";
  assert(feed(hello+std::string(6143-hello.size(),' ')+"\n")==1);
  assert(feed(hello+std::string(6144-hello.size(),' ')+"\n")==0);
  for(size_t i=0;i<lab.size();++i) assert(feed(lab.substr(0,i)+"\n")==0);
  for(const char* bad:{"{\"t\":\"hello\"}junk","{\"t\":\"hello\",}","{\"t\":\"bogus\"}","{\"t\":\"lab\"}","{\"t\":\"hello\",\"bad\":[0,]}","{\"t\":\"hello\",\"n\":01}"}) assert(feed(std::string(bad)+"\n")==0);
  assert(feed(std::string("{\"t\":\"hello\"}")+char(0)+"\n")==0);
  std::mt19937 rng(17011);
  for(int k=0;k<24000;++k) {
    std::string data;
    if(k%2) { data=lab; for(unsigned i=0;i<1+rng()%8;++i) data[rng()%data.size()]=char(rng()%256); }
    else for(unsigned i=0,n=rng()%7000;i<n;++i) data+=char(rng()%256);
    feed(data+"\n"); assert(feed(hello+"\n")==1);
  }
}
