// SPDX-License-Identifier: MIT
#include "protocol.h"
#include <limits.h>
#include <stdlib.h>
#include <string.h>
namespace rh {
namespace {
int hex(char c) { if(c>='0'&&c<='9') return c-'0'; if(c>='a'&&c<='f') return c-'a'+10; if(c>='A'&&c<='F') return c-'A'+10; return -1; }
bool digit(char c) { return c>='0'&&c<='9'; }
}
bool Wire::byte(uint8_t c, Frame& out) {
  if(c=='\n') {
    line[size]='\0'; bool ok=!discard && size && parse(out);
    size=0; discard=cr=false; return ok;
  }
  if(discard) return false;
  if(cr) discard=true;
  else if(c=='\r') cr=true;
  else if(c<32 || c>126 || size==MaxLine) discard=true;
  else line[size++]=char(c);
  return false;
}
void Wire::white() { while(line[pos]==' ') ++pos; }
bool Wire::string() {
  ++pos;
  while(pos<size) {
    char c=line[pos++]; if(c=='"') return true;
    if(c!='\\') continue;
    if(pos==size) return false;
    c=line[pos++];
    if(c=='u') { for(int i=0;i<4;++i) if(pos==size || hex(line[pos++])<0) return false; }
    else if(!strchr("\"\\/bfnrt",c)) return false;
  }
  return false;
}
bool Wire::value(unsigned depth) {
  white();
  if(pos==size || count==sizeof(token)/sizeof(*token) || depth>12) return false;
  auto& t=token[count++]; t.begin=pos; t.kind=line[pos];
  if(t.kind=='"') { if(!string()) return false; }
  else if(t.kind=='{' || t.kind=='[') {
    char closer=t.kind=='{' ? '}' : ']'; ++pos; white();
    if(line[pos]!=closer) {
      for(;;) {
        if(t.kind=='{') {
          if(line[pos]!='"' || !value(depth+1)) return false;
          white(); if(line[pos]!=':') return false; ++pos;
        }
        if(!value(depth+1)) return false;
        white(); if(line[pos]!=',') break; ++pos; white();
      }
    }
    if(line[pos]!=closer) return false;
    ++pos;
  } else if(t.kind=='t' || t.kind=='f' || t.kind=='n') {
    const char* word=t.kind=='t'?"true":t.kind=='f'?"false":"null";
    size_t len=strlen(word); if(len>size-pos || memcmp(line+pos,word,len)) return false; pos+=len;
  } else {
    t.kind='0'; if(line[pos]=='-') ++pos;
    if(line[pos]=='0') ++pos;
    else { if(!digit(line[pos])) return false; do { ++pos; } while(digit(line[pos])); }
    if(line[pos]=='.') { ++pos; if(!digit(line[pos])) return false; while(digit(line[pos])) ++pos; }
    if(line[pos]=='e'||line[pos]=='E') {
      ++pos; if(line[pos]=='+' || line[pos]=='-') ++pos;
      if(!digit(line[pos])) return false;
      while(digit(line[pos])) ++pos;
    }
  }
  t.end=pos; t.next=count; return true;
}
bool Wire::text(int i,char* out,size_t cap,bool clip) const {
  if(i<0 || token[i].kind!='"' || !cap) return false;
  size_t n=0;
  for(unsigned p=token[i].begin+1;p<unsigned(token[i].end-1);++p) {
    char c=line[p];
    if(c=='\\') {
      c=line[++p];
      if(c=='u') { int u=0; for(int j=0;j<4;++j) u=u*16+hex(line[++p]); c=(u>=32&&u<=126)?char(u):'?'; }
      else if(c!='"'&&c!='\\'&&c!='/') c=' ';
    }
    if(n==cap-1) { if(!clip) return false; break; }
    out[n++]=c;
  }
  out[n]=0; return true;
}
int Wire::field(const char* name) const {
  char key[24];
  for(int i=1;i<count;) {
    if(text(i,key,sizeof key) && !strcmp(key,name)) return i+1;
    i=token[i+1].next;
  }
  return -1;
}
bool Wire::integer(int i,int64_t& out) const {
  if(i<0 || token[i].kind!='0') return false;
  unsigned p=token[i].begin; bool neg=line[p]=='-'; if(neg) ++p;
  uint64_t v=0, limit=uint64_t(INT64_MAX)+neg;
  for(;p<token[i].end;++p) {
    if(!digit(line[p]) || v>(limit-(line[p]-'0'))/10) return false;
    v=v*10+(line[p]-'0');
  }
  out=neg?(v==limit?INT64_MIN:-int64_t(v)):int64_t(v); return true;
}
bool Wire::parse(Frame& out) {
  pos=count=0;
  if(!value(0) || token[0].kind!='{') return false;
  white(); if(pos!=size) return false;
  char kind[8]; if(!text(field("t"),kind,sizeof kind)) return false;
  if(!strcmp(kind,"hello")) { out.type=Type::Hello; return true; }
  if(!strcmp(kind,"setup")) {
    int u=field("url");
    if(u<0 || token[u].kind!='"' || token[u].end-token[u].begin==2 ||
       !text(field("l1"),out.l1,sizeof out.l1,true) || !text(field("l2"),out.l2,sizeof out.l2,true)) return false;
    out.urlTooLong=!text(u,out.url,sizeof out.url);
    if(out.urlTooLong) out.url[0]=0;
    out.type=Type::Setup; return true;
  }
  if(!strcmp(kind,"err")) {
    if(!text(field("msg"),out.msg,sizeof out.msg,true)) return false;
    out.type=Type::Error; return true;
  }
  if(!strcmp(kind,"side")) {
    char side[8]; if(!text(field("pi"),side,sizeof side)) return false;
    out.piLeft=!strcmp(side,"left");
    if(!out.piLeft && strcmp(side,"right")) return false;
    out.type=Type::Side; return true;
  }
  if(strcmp(kind,"lab")) return false;
  auto cols=[&](int i,int* dst,int n) {
    if(i<0 || token[i].kind!='[') return false;
    int end=token[i].next; ++i;
    for(int j=0;j<n;++j) { if(i>=end) return false; dst[j]=i; i=token[i].next; }
    return i==end;
  };
  auto small=[&](int i,int& dst,int lo=-1,int hi=INT_MAX) {
    int64_t v; if(!integer(i,v)||v<lo||v>hi) return false; dst=int(v); return true;
  };
  auto big=[&](int i,int64_t& dst) { return integer(i,dst)&&dst>=-1; };
  auto temperature=[&](int i,double& dst) {
    if(token[i].kind!='0') return false;
    char* end=nullptr;
    double d=strtod(line+token[i].begin,&end);
    if(end!=line+token[i].end || !(d>=-9999 && d<=9999)) return false;
    dst=d; return true;
  };
  auto letter=[&](int i,char& dst) { char x[2]; if(!text(i,x,2) || !x[0]) return false; dst=x[0]; return true; };
  auto rows=[&](const char* key,int maximum,uint8_t& n,auto row) {
    int i=field(key); if(i<0 || token[i].kind!='[') return false;
    int end=token[i].next; n=0;
    for(++i;i<end;i=token[i].next) { if(n>=maximum || !row(i,n)) return false; ++n; }
    return true;
  };
  Lab& l=out.lab; int c[10];
  if(!cols(field("sum"),c,5) || !small(c[0],l.hostsUp) || !small(c[1],l.hosts) ||
     !small(c[2],l.guestsUp) || !small(c[3],l.guests) || !small(c[4],l.alerts)) return false;
  if(!rows("h",MaxHosts,l.nh,[&](int i,int n) {
    auto& h=l.h[n]; return cols(i,c,10) && text(c[0],h.name,sizeof h.name,true) && letter(c[1],h.kind) &&
      small(c[2],h.status,-1,3) && small(c[3],h.cpu,-1,1000) && big(c[4],h.memUsed) && big(c[5],h.memTotal) &&
      big(c[6],h.uptime) && temperature(c[7],h.temp) && small(c[8],h.guestsUp) && small(c[9],h.guests);
  }) || !rows("g",MaxGuests,l.ng,[&](int i,int n) {
    auto& g=l.g[n]; return cols(i,c,4) && text(c[0],g.name,sizeof g.name,true) && small(c[1],g.host) &&
      small(c[2],g.status,-1,3) && letter(c[3],g.kind);
  }) || !rows("s",MaxStorage,l.ns,[&](int i,int n) {
    auto& s=l.s[n]; return cols(i,c,5) && text(c[0],s.name,sizeof s.name,true) && small(c[1],s.host) &&
      small(c[2],s.status,-1,3) && big(c[3],s.used) && big(c[4],s.total);
  }) || !rows("a",MaxAlerts,l.na,[&](int i,int n) {
    auto& a=l.a[n]; return cols(i,c,2) && small(c[0],a.level,1,2) && text(c[1],a.text,sizeof a.text,true);
  })) return false;
  out.type=Type::Lab; return true;
}
}
