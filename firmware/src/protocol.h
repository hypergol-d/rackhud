// SPDX-License-Identifier: MIT
#pragma once
#include <stddef.h>
#include <stdint.h>
namespace rh {
constexpr int MaxLine=6143, MaxHosts=12, MaxGuests=40, MaxStorage=16, MaxAlerts=8;
constexpr char DefaultUrl[]="HTTPS://HYPRMINI.COM/RACKHUD/START";
enum class Type : uint8_t { Hello, Setup, Lab, Error, Side };
struct Host { char name[21], kind; int status, cpu; int64_t memUsed, memTotal, uptime; double temp; int guestsUp, guests; };
struct Guest { char name[21]; int host, status; char kind; };
struct Store { char name[21]; int host, status; int64_t used, total; };
struct Alert { char text[49]; int level; };
struct Lab {
  int hostsUp, hosts, guestsUp, guests, alerts;
  uint8_t nh, ng, ns, na;
  Host h[MaxHosts]; Guest g[MaxGuests]; Store s[MaxStorage]; Alert a[MaxAlerts];
};
struct Frame { Type type; Lab lab; char url[513], l1[65], l2[65], msg[101]; bool urlTooLong, piLeft; };
class Wire {
 public:
  // True only on a complete, recognized, valid frame; out is usable only then.
  bool byte(uint8_t c, Frame& out);
 private:
  struct Token { uint16_t begin,end,next; char kind; };
  char line[MaxLine+1]; Token token[1024];
  uint16_t size=0, pos=0, count=0;
  bool discard=false, cr=false;
  bool parse(Frame& out);
  void white();
  bool string();
  bool value(unsigned depth);
  int field(const char* name) const;
  bool text(int i,char* out,size_t cap,bool clip=false) const;
  bool integer(int i,int64_t& out) const;
};
}
