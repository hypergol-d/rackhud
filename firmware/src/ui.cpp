// SPDX-License-Identifier: MIT
#include "ui.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
namespace rh {
namespace {
using F=Face;
constexpr int L=12, R=308, Footer=212;
const char* pageName(Page p) {
  switch(p) { case Page::Systems:return "Systems"; case Page::Guests:return "Guests"; case Page::Storage:return "Storage";
    case Page::Alerts:return "Alerts"; default:return "Overview"; }
}
const char* state(int n) { return n==1?"Up":n==0?"Down":n==2?"Warning":"Unknown"; }
Color stateColor(int n) { return n==1?Good:n==0?Bad:n==2?Warn:Label; }
const char* hostKind(char k) {
  switch(k) { case 'r':return "RackHUD"; case 'x':return "Proxmox"; case 't':return "TrueNAS";
    case 'u':return "Unraid"; case 's':return "Synology"; case 'l':return "Linux"; case 'd':return "Docker";
    case 'm':return "macOS"; case 'w':return "Windows"; default:return "System"; }
}
const char* guestKind(char k) { return k=='v'?"VM":k=='l'?"LXC":k=='c'?"Container":"Guest"; }
const char* hostName(const Lab& l,int n) { return n>=0 && n<l.nh?l.h[n].name:"Unknown host"; }
void number(char* s,size_t n,int a) { if(a<0) std::snprintf(s,n,"--"); else std::snprintf(s,n,"%d",a); }
void count(char* s,size_t n,int up,int total) {
  char a[16],b[16]; number(a,sizeof a,up); number(b,sizeof b,total); std::snprintf(s,n,"%s / %s",a,b);
}
void sizeText(char* p,size_t n,int64_t mb) {
  if(mb<0) { std::snprintf(p,n,"--"); return; }
  const char* unit="MB"; double a=double(mb);
  if(mb>=1000000) { a/=1000000; unit="TB"; } else if(mb>=1000) { a/=1000; unit="GB"; }
  std::snprintf(p,n,a<10 && mb>=1000?"%.1f %s":"%.0f %s",a,unit);
}
int usedPercent(int64_t use,int64_t total) {
  if(use<0 || total<=0) return -1;
  return int(std::min(100.0,100.0*double(use)/double(total)+0.5));
}
void percent(char* out,size_t n,int p) { if(p<0) std::snprintf(out,n,"--"); else std::snprintf(out,n,"%d%%",p); }
int cpuPercent(int cpu) { return cpu<0?-1:(cpu+5)/10; }
void right(Canvas& c,int x,int b,F f,Color k,Color s,const char* p) { c.text(x-c.width(f,p),b,f,k,s,p); }
void bar(Canvas& c,int x,int y,int w,int p,Color cc) {
  c.rect(x,y,w,5,Track); if(p>0) c.rect(x,y,std::max(1,w*p/100),5,cc);
}
void meter(Canvas& c,int x,int y,int w,const char* label,int p,Color fg,Color secondary,Color cc) {
  char num[12]; percent(num,sizeof num,p);
  c.text(x,y,F::Label,secondary,Panel,label);
  right(c,x+w,y,F::Word,fg,Panel,num);
  bar(c,x,y+6,w,p,cc);
}
void smallMetric(Canvas& c,int x,int y,const char* name,const char* val,Color fg,Color secondary) {
  c.text(x,y,F::Label,secondary,Panel,name);
  c.text(x,y+21,F::Body,fg,Panel,val,84);
}
const char* guestState(int n) { return n==1?"Running":n==0?"Stopped":state(n); }
void pageFooter(Canvas& c,const App& a,uint32_t now) {
  c.rect(0,Footer,Width,Height-Footer,Panel); c.rect(0,Footer,Width,1,Border);
  char t[80];
  if(a.note) c.text(L,231,F::Label,Accent,Panel,"Menu opened on the 7 inch screen",R-L);
  else if(a.error[0]) {
    if(c.width(F::Label,a.error)<=R-L) c.text(L,231,F::Label,Bad,Panel,a.error,R-L);
    else c.wrap(L,223,F::Mono,Bad,Panel,a.error,R-L,2,12);
  }
  else if(a.stale) {
    uint32_t sec=(now-a.lastLab)/1000;
    std::snprintf(t,sizeof t,"No data from the Pi for %lu %s",(unsigned long)(sec<60?sec:sec/60),sec<60?"sec":"min");
    c.text(L,231,F::Label,Warn,Panel,t,R-L);
  } else {
    const bool can=a.maxOffset(a.page)>0;
    c.text(L,231,F::Label,a.browse?Accent:Label,Panel,a.browse?"Turn to browse   /   Press to exit":can?"Turn: pages   /   Press: browse":"Turn: pages",R-L-65);
    int i=0,n=0;
    for(int q=0;q<int(Page::End);++q) if(a.enabled(Page(q))) { if(Page(q)==a.page) i=n; ++n; }
    for(int d=0;d<n;++d) c.rect(R-6-(n-1-d)*11,223,6,5,d==i?Accent:Border);
  }
}
void overview(Canvas& c,const App& a,Color fg,Color sub) {
  const auto& l=a.lab;
  int down=0,warn=0,unknown=0,busy=-1;
  for(int i=0;i<l.nh;++i) {
    int s=l.h[i].status; down+=s==0; warn+=s==2; unknown+=s!=0 && s!=1 && s!=2;
    if(l.h[i].cpu>=0 && (busy<0 || l.h[i].cpu>l.h[busy].cpu)) busy=i;
  }
  char msg[64], num[36];
  int alarms=std::max(int(l.na),l.alerts);
  const char* summary="All systems OK"; Color cc=Good;
  if(down || (l.hosts>0 && l.hostsUp>=0 && l.hostsUp<l.hosts && !warn && !unknown)) { summary="Systems offline"; cc=Bad; }
  else if(alarms>0 || warn) { summary="Needs attention"; cc=Warn; }
  else if(unknown || !l.nh || l.hostsUp<0) { summary="Health unknown"; cc=Label; }
  if(a.stale || a.error[0]) cc=Muted;
  c.rect(L,49,3,19,cc); c.text(L+11,65,F::Body,cc,Bg,summary,168);
  if(alarms<0) std::snprintf(msg,sizeof msg,"Alerts: --");
  else std::snprintf(msg,sizeof msg,"%d %s",alarms,alarms==1?"alert":"alerts");
  right(c,R,65,F::Label,cc,Bg,msg);
  int w=144;
  c.rect(L,78,w,57,Panel); c.rect(164,78,w,57,Panel);
  c.text(L+9,96,F::Label,sub,Panel,"Systems up");
  c.text(173,96,F::Label,sub,Panel,"Guests running");
  count(num,sizeof num,l.hostsUp,l.hosts); c.text(L+9,124,F::Value,fg,Panel,num,w-18);
  count(num,sizeof num,l.guestsUp,l.guests); c.text(173,124,F::Value,fg,Panel,num,w-18);
  c.rect(L,145,R-L,57,Panel);
  int p=busy<0?-1:cpuPercent(l.h[busy].cpu);
  const char* loadLabel=l.nh==1 && l.h[0].kind=='r'?"Pi CPU load":"Highest CPU load";
  c.text(L+9,164,F::Label,sub,Panel,loadLabel);
  c.text(L+9,190,F::Label,fg,Panel,busy>=0?l.h[busy].name:"No reading",166);
  percent(num,sizeof num,p); right(c,R-9,175,F::Word,fg,Panel,num);
  bar(c,194,184,105,p,a.stale||a.error[0]?Muted:Accent);
}
void systems(Canvas& c,const App& a,Color fg,Color sub,bool dim) {
  const auto& h=a.lab.h[a.offset];
  c.text(L,69,F::Head,fg,Bg,h.name,R-L);
  c.text(L,90,F::Label,sub,Bg,hostKind(h.kind));
  right(c,R,90,F::Label,dim?Muted:stateColor(h.status),Bg,state(h.status));
  c.rect(L,101,144,48,Panel); c.rect(164,101,144,48,Panel);
  meter(c,L+9,124,126,"CPU",cpuPercent(h.cpu),fg,sub,dim?Muted:Accent);
  meter(c,173,124,126,"Memory",usedPercent(h.memUsed,h.memTotal),fg,sub,dim?Muted:Accent);
  c.rect(L,157,R-L,45,Panel);
  char b[40];
  if(h.temp==-1) std::snprintf(b,sizeof b,"--");
  else std::snprintf(b,sizeof b,h.temp==int(h.temp)?"%.0f C":"%.1f C",h.temp);
  smallMetric(c,L+9,174,"Temp",b,fg,sub);
  if(h.uptime<0) std::snprintf(b,sizeof b,"--");
  else if(h.uptime<3600) std::snprintf(b,sizeof b,"%lld min",(long long)(h.uptime/60));
  else if(h.uptime<86400) std::snprintf(b,sizeof b,"%lld h %lld m",(long long)(h.uptime/3600),(long long)(h.uptime/60%60));
  else std::snprintf(b,sizeof b,"%lld d %lld h",(long long)(h.uptime/86400),(long long)(h.uptime/3600%24));
  smallMetric(c,112,174,"Uptime",b,fg,sub);
  count(b,sizeof b,h.guestsUp,h.guests); smallMetric(c,218,174,"Guests up",b,fg,sub);
}
void guests(Canvas& c,const App& a,Color fg,Color sub,bool dim) {
  for(int i=0;i<GuestRows && i+a.offset<a.lab.ng;++i) {
    const auto& g=a.lab.g[i+a.offset]; int y=48+40*i;
    c.rect(L,y,R-L,37,Panel);
    c.text(L+8,y+16,F::Body,fg,Panel,g.name,205);
    right(c,R-8,y+16,F::Label,dim?Muted:g.status==0?Label:stateColor(g.status),Panel,guestState(g.status));
    char t[48]; std::snprintf(t,sizeof t,"%s  /  %s",hostName(a.lab,g.host),guestKind(g.kind));
    c.text(L+8,y+32,F::Label,sub,Panel,t,277);
  }
}
void storage(Canvas& c,const App& a,Color fg,Color sub,bool dim) {
  for(int i=0;i<StoreRows && i+a.offset<a.lab.ns;++i) {
    const auto& s=a.lab.s[i+a.offset]; int y=48+53*i;
    int p=usedPercent(s.used,s.total);
    auto color=dim?Muted:stateColor(s.status);
    c.rect(L,y,R-L,49,Panel);
    c.text(L+8,y+16,F::Body,fg,Panel,s.name,195);
    right(c,R-8,y+16,F::Label,color,Panel,s.status==1?"Healthy":s.status==0?"Offline":state(s.status));
    char total[22], b[48], n[12]; sizeText(total,sizeof total,s.total); percent(n,sizeof n,p);
    std::snprintf(b,sizeof b,"%s of %s",n,total);
    c.text(L+8,y+33,F::Label,sub,Panel,hostName(a.lab,s.host),R-L-24-c.width(F::Mono,b));
    right(c,R-8,y+33,F::Mono,fg,Panel,b);
    bar(c,L+8,y+39,R-L-16,p,color);
  }
}
void alerts(Canvas& c,const App& a,Color fg,bool dim) {
  for(int i=0;i<AlertRows && i+a.offset<a.lab.na;++i) {
    const auto& d=a.lab.a[i+a.offset]; int y=48+53*i;
    Color color=dim?Muted:d.level==2?Bad:Warn;
    c.rect(L,y,R-L,49,Panel); c.rect(L,y,3,49,color);
    c.text(L+9,y+13,F::Mono,color,Panel,d.level==2?"CRITICAL":"WARNING");
    c.wrap(L+9,y+29,F::Label,fg,Panel,d.text,R-L-16,2,15);
  }
}
}
void Ui::setup(Canvas& c,const App& a) {
  const bool custom=a.explicitSetup && a.showingSetup && !a.forcedQr;
  const bool capExceeded=custom && a.urlTooLong;
  const char* content=custom && !capExceeded?a.url:DefaultUrl;
  if(std::strcmp(content,encoded)) {
    std::strcpy(encoded,content);
    uint8_t temp[qrcodegen_BUFFER_LEN_FOR_VERSION(MaxQrVersion)];
    // Prefer medium error correction; retry at low only for long URLs.
    auto encode=[&](const char* url,qrcodegen_Ecc ecc) {
      return qrcodegen_encodeText(url,temp,qr,ecc,1,MaxQrVersion,qrcodegen_Mask_AUTO,true);
    };
    fallback=!encode(content,qrcodegen_Ecc_MEDIUM) && !encode(content,qrcodegen_Ecc_LOW);
    if(fallback) encode(DefaultUrl,qrcodegen_Ecc_MEDIUM);
  }
  int n=qrModules(), px=198/(n+8), side=(n+8)*px;
  int x=8+(198-side)/2, y=8+(198-side)/2;
  c.rect(x,y,side,side,White);
  for(int j=0;j<n;++j) for(int i=0;i<n;++i) if(qrcodegen_getModule(qr,i,j)) c.rect(x+(i+4)*px,y+(j+4)*px,px,px,Black);
  constexpr int X=217, W=98;
  c.text(X,43,F::Word,Text,Bg,"hypr");
  c.text(X+c.width(F::Word,"hypr"),43,F::Word,Brand,Bg,"MINI");
  c.rect(X,53,91,1,Border);
  if(custom && !fallback && !capExceeded) {
    c.wrap(X,78,F::Body,Text,Bg,a.l1,W,3,20);
    c.wrap(X,145,F::Label,Label,Bg,a.l2,W,3,17);
  } else {
    c.text(X,80,F::Body,Text,Bg,"Set up your",W);
    c.text(X,106,F::Subhead,Text,Bg,"RackHUD",W);
    c.text(X,143,F::Label,Label,Bg,"Scan or go to",W);
    c.text(X,163,F::Label,Text,Bg,"hyprmini.com",W);
    c.text(X,180,F::Label,Text,Bg,"/rackhud",W);
  }
  c.rect(0,Footer,Width,Height-Footer,Panel); c.rect(0,Footer,Width,1,Border);
  const char* status=a.note?"Menu opened on the 7 inch screen":a.forcedQr?"Use any control to leave the guide":
     a.error[0]?a.error:(fallback||capExceeded)?"Setup link too long; showing guide":custom?"Setup link from the Pi":"Waiting for the Pi";
  c.text(L,231,F::Label,a.note?Accent:a.error[0]&&!a.forcedQr?Bad:Label,Panel,status,R-L);
}
void Ui::draw(Canvas& c,const App& a,uint32_t now) {
  c.rect(0,0,Width,Height,Bg);
  if(a.setup()) { setup(c,a); return; }
  const bool dim=a.stale || a.error[0];
  Color fg=dim?Muted:Text, sub=dim?Muted:Label;
  c.text(L,31,F::Head,Text,Bg,pageName(a.page));
  const char* link=a.error[0]?"PI ERROR":a.stale?"LAST DATA":"LIVE";
  char page[32]{}; int last=0;
  switch(a.page) { case Page::Systems:last=a.lab.nh; break; case Page::Guests:last=a.lab.ng; break;
    case Page::Storage:last=a.lab.ns; break; case Page::Alerts:last=a.lab.na; break; default:break; }
  if(last) {
    int rows=a.page==Page::Guests?GuestRows:a.page==Page::Storage?StoreRows:a.page==Page::Alerts?AlertRows:1;
    int end=std::min(a.offset+rows,last);
    if(rows==1 || end==a.offset+1) std::snprintf(page,sizeof page,"%d / %d",a.offset+1,last);
    else std::snprintf(page,sizeof page,"%d-%d / %d",a.offset+1,end,last);
    right(c,R,35,F::Mono,a.browse?Accent:Label,Bg,page);
  }
  right(c,R,last?18:28,F::Mono,a.error[0]?Bad:a.stale?Warn:Good,Bg,link);
  c.rect(0,41,Width,1,Border);
  switch(a.page) {
    case Page::Systems: systems(c,a,fg,sub,dim); break;
    case Page::Guests: guests(c,a,fg,sub,dim); break;
    case Page::Storage: storage(c,a,fg,sub,dim); break;
    case Page::Alerts: alerts(c,a,fg,dim); break;
    default: overview(c,a,fg,sub); break;
  }
  pageFooter(c,a,now);
}
}
