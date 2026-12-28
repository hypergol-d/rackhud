#!/usr/bin/env python3
"""Loopback RackHUD contract fixture. No probes, installers or hardware actions."""
import argparse
import copy
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

from mock_qr import svg_qr

WEB = Path(__file__).resolve().parents[2] / 'src' / 'web'
COUNTRIES = [
    {'code': 'AU', 'name': 'Australia', 'zones': ['Australia/Sydney', 'Australia/Perth']},
    {'code': 'CA', 'name': 'Canada', 'zones': ['America/Toronto', 'America/Vancouver']},
    {'code': 'GB', 'name': 'United Kingdom', 'zones': ['Europe/London']},
    {'code': 'JP', 'name': 'Japan', 'zones': ['Asia/Tokyo']},
    {'code': 'US', 'name': 'United States', 'zones': ['America/Chicago', 'America/Denver', 'America/Los_Angeles', 'America/New_York']},
]
SCENARIOS = ('setup', 'existing', 'offline', 'panel-missing', 'panel-silent', 'flash-error', 'solo', 'home', 'dense', 'stale', 'lab-error', 'holding', 'desktop', 'factory')
FIRMWARES = [dict(id='status', name='Live stats', about='Shows systems, guests, storage and alerts.', version='0.1.0'),
             dict(id='service', name='Service screen', about='Shows connection information for the small screen.', version='0.1.0')]
CSP = "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'"
GIB = 1024**3


def network(online, ssid=None):
    return dict(online=online, internet=online, ip='192.0.2.50' if online else None, iface=('wlan0' if ssid else 'eth0') if online else None,
                kind=('wifi' if ssid else 'ethernet') if online else 'none', speed=(144 if ssid else 1000) if online else None, ssid=ssid, mdns='rackhud.local')


class Fixture:
    def __init__(self, scenario, restart_seconds=6):
        self.lock = threading.RLock()
        self.restart_seconds = restart_seconds
        self.reset(scenario)

    def reset(self, scenario):
        setup = scenario in ('setup', 'existing', 'offline', 'panel-missing', 'panel-silent', 'flash-error')
        needs = setup and scenario != 'existing'
        connected = scenario != 'panel-missing'
        firmware = 'status' if connected and scenario not in ('panel-silent', 'flash-error') else None
        self.scenario = scenario
        self.state = dict(version='0.1.0', phase='setup' if setup else 'ready', local=True,
                          account=dict(needed=needs, name=None if needs else 'rackadmin'),
                          device=dict(hostname='rackhud', model='Raspberry Pi 5 Model B Rev 1.1', ram=2*GIB, os='Debian GNU/Linux 13 (trixie)'),
                          net=network(scenario != 'offline'), time=dict(tz='America/Los_Angeles', country='US', synced=True, now=0), ssh=dict(enabled=False),
                          display=dict(mode=None if setup else ('url' if scenario=='holding' else 'desktop' if scenario=='desktop' else 'monitor'),
                                       url='http://wallboard.test/board' if scenario=='holding' else None, idle_return=60, zoom=1.0),
                          panel=dict(connected=connected, firmware=firmware, version='0.1.0' if firmware else None, bundled='0.1.0', busy=None, side='left'),
                          lan=dict(open=False,url=None,code=None,link=None,expires=None), lab=dict(ready=scenario!='lab-error',detail=''),
                          power=dict(low_now=False,low_seen=False,throttled=False), storage=dict(root=dict(used=6*GIB,total=28*GIB),nvme=None),factory=scenario=='factory')
        self.pending=None
        self.join_code='K7QM'
        self.lan_url=None
        self.cut_from=self.cut_until=0
        self.flash_at=None
        self.flash_id=None
        self.update_at=None
        self.scan_at=None
        self.seq=0
        self.events=[]
        self.trusted=set()
        self.removed=set()
        self.attempts={}
        self.ready=False
        self.update=dict(current='0.1.0',available='0.1.1',busy=False,checking=False,checked=1,error=None)

    def tick(self):
        t=time.time()
        self.state['time']['now']=int(t)
        lan=self.state['lan']
        if lan['expires'] and t>lan['expires']:
            self.join_code='M8WT' if self.join_code=='K7QM' else 'K7QM'
            lan.update(open=False,url=None,code=None,link=None,expires=None)
        if self.flash_at:
            elapsed=t-self.flash_at
            panel=self.state['panel']
            if elapsed<7: panel['busy']=dict(action='flash',percent=int(elapsed/7*100))
            else:
                self.flash_at=None
                panel['busy']=None
                if self.scenario=='flash-error':panel['error']='The small screen did not respond after flashing. Check the USB data cable and try again.'
                else:panel.update(firmware=self.flash_id,version='0.1.0',error=None)
        if self.update_at and t-self.update_at>6:
            self.update_at=None
            self.update.update(current=self.update['available'],available=None,busy=False)

    def open_lan(self, host):
        self.lan_url=self.lan_url or f'http://{host}'
        self.state['lan'].update(open=True,url=self.lan_url,code=self.join_code,
                                 link=f'{self.lan_url}/?c={self.join_code}',expires=int(time.time())+1800)
        return self.state['lan']

    def join(self):
        lan=self.state['lan']
        if not lan['open']:return dict(code=None,command=None,expires=None)
        return dict(code=lan['code'],command=f"curl -fsSL {lan['url']}/add/{lan['code']} | sh",expires=lan['expires'])

    def lab(self):
        count=11 if self.scenario=='dense' else 3 if self.scenario in ('home','stale','factory') else 0
        names=['atlas','blackbird-storage','cedar-node-03-with-an-unusually-long-host-name','delta','edge','forge','gateway','helios','iris','juno','kepler']
        types=['proxmox','truenas','linux','unraid','synology','proxmox','docker','linux','linux','windows','macos']
        all_hosts=[]; guests=[]; storage=[]
        for i in range(count):
            host_id=f'h{i+1}'
            status='down' if i==2 else 'warn' if i==1 else 'up'
            total_guests=(0 if i==1 else 6) if count==11 else 3 if i==0 else 0
            if host_id in self.removed:continue
            item=dict(id=host_id,name=names[i],kind=types[i],self=False,status=status,cpu=None if status=='down' else .38+i*.033,
                      mem=dict(used=None if status=='down' else (7+i)*GIB,total=32*GIB),uptime=None if status=='down' else 1378530+i*834,
                      temp=None if i in (2,3) else 44+i,guests=dict(up=max(0,total_guests-1),total=total_guests) if total_guests else None,
                      note='No recent readings from this system.' if status=='down' else None,cpu_hist=[] if status=='down' else [((j*7+i*10)%19)/42+.03 for j in range(23)])
            all_hosts.append(item)
            for j in range(total_guests):
                guest_names=['immich','storage-replication-worker-with-a-very-long-name','pihole','backups','paperless','home assistant']
                guests.append(dict(id=f'{host_id}-g{j}',name=guest_names[j],host=host_id,kind='lxc' if j%2 else 'vm',status='down' if j==1 else 'up',cpu=.09+j*.013,mem=dict(used=GIB,total=3*GIB)))
            pool_count=(2 if i<9 else 1 if i==9 else 0) if count==11 else 1 if i<2 else 0
            for j in range(pool_count):
                bad=i==1 and j==0
                storage.append(dict(id=f'{host_id}-s{j}',name='backup-pool-cold-storage' if j else 'tank' if i==1 else 'local-nvme',host=host_id,kind='pool',status='warn' if bad else 'up',used=int((.94 if bad else .34+.1*j)*800*GIB),total=800*GIB,health='DEGRADED' if bad else 'ONLINE'))
        for a in self.attempts.values():
            if a['state']=='connected' and a['id'] not in self.removed:
                all_hosts.append(dict(id=a['id'],name=a['name'],kind=a['kind'],self=False,status='up',cpu=.14,mem=dict(used=GIB,total=4*GIB),uptime=600,temp=None,guests=None,note=None,cpu_hist=[.08,.15,.14]))
        own=dict(id='self',name='rackhud',kind='rackhud',self=True,status='up',cpu=.07,mem=dict(used=690*1024**2,total=2*GIB),uptime=92816,temp=48.5,guests=None,note=None,cpu_hist=[.07,.14,.13,.09,.24,.18,.06,.09,.17,.07])
        storage.append(dict(id='root',name='System card',host='self',kind='disk',status='up',used=6*GIB,total=28*GIB,health='Healthy'))
        alerts=[]
        if any(x['id']=='h3' for x in all_hosts):alerts.append(dict(id='down',level='critical',title='Cedar is not responding',host='h3',since=int(time.time())-50))
        if any(x['id']=='h2' for x in all_hosts):alerts.append(dict(id='pool',level='warn',title='Tank is 94% full',host='h2',since=int(time.time())-504))
        broken=self.scenario=='lab-error'
        return dict(v=1,at=int(time.time())-(90 if self.scenario=='stale' else 0),ok=not broken,
                    error='RackHUD could not reach the monitoring service. The service may still be starting after an update. Try again in a minute, or open Software update from the menu for more information.' if broken else None,
                    hosts=sorted(all_hosts,key=lambda x:x['name'])+[own],guests=sorted(guests,key=lambda x:(x['host'],x['name'])),storage=sorted(storage,key=lambda x:(x['host'],x['name'])),alerts=alerts)


class MockServer(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True

    def __init__(self, address, fixture, lan=False, auth=False, quiet=False):
        self.fixture,self.lan,self.auth,self.quiet=fixture,lan,auth,quiet
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        if not self.server.quiet: super().log_message(format,*args)

    def send_value(self,value,status=200,mime='application/json',headers=None):
        if mime=='application/json': data=json.dumps(value).encode()
        else: data=value.encode() if isinstance(value,str) else value
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Content-Security-Policy',CSP)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        for key,val in (headers or {}).items():self.send_header(key,val)
        self.end_headers()
        try:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):pass

    def error(self,text,status=400):
        self.send_value({'error':text},status)

    def do_GET(self): self.route(False)
    def do_POST(self): self.route(True)

    def route(self,post):
        fixture=self.server.fixture
        target=urlsplit(self.path)
        path=target.path
        query=parse_qs(target.query)
        host=self.headers.get('Host','')
        if not re.fullmatch(r'(?:127\.0\.0\.1|localhost)(?::\d+)?',host):return self.error('Unexpected host.',421)
        if path=='/':
            headers={}
            if self.server.lan and query.get('c',[''])[0]==fixture.join_code:
                headers['Set-Cookie']=f'rackhud_mock={fixture.join_code}; Path=/; HttpOnly; SameSite=Strict'
            return self.send_value((WEB/'index.html').read_bytes(),mime='text/html; charset=utf-8',headers=headers)
        if not path.startswith(('/api/','/add/','/__mock/')) and path!='/healthz':
            asset=(WEB/path.lstrip('/')).resolve()
            if not post and WEB in asset.parents and asset.is_file():return self.send_value(asset.read_bytes(),mime=mimetypes.guess_type(asset.name)[0] or 'application/octet-stream')
            return self.error('Not found.',404)
        if post and self.headers.get('X-RackHUD')!='1':return self.error('RackHUD header required.',403)
        if post:
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=65536:raise ValueError
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError
            except (ValueError,UnicodeDecodeError):return self.error('Expected a JSON object.')
        else:body={}
        if path=='/api/kiosk/next' and not post and not self.server.lan:
            try:after=int(query.get('after',['0'])[0]);timeout=min(25,max(0,float(query.get('timeout',['0'])[0])))
            except ValueError:return self.error('Invalid poll parameters.')
            until=time.monotonic()+timeout
            while fixture.seq<=after and time.monotonic()<until:time.sleep(.1)
        with fixture.lock:
            fixture.tick()
            if path=='/__mock/scenario' and post:
                scenario=body.get('scenario')
                if scenario not in SCENARIOS:return self.error('Unknown mock scenario.')
                fixture.reset(scenario);return self.send_value({'ok':True})
            if path=='/__mock/control' and post:
                if 'reachable' in body:fixture.ready=bool(body['reachable'])
                if 'expire' in body:fixture.state['lan']['expires']=int(time.time())-1
                if 'drop' in body:fixture.cut_from=time.time();fixture.cut_until=time.time()+float(body['drop'])
                return self.send_value({'ok':True})
            if fixture.cut_from<=time.time()<fixture.cut_until:return self.error('The Pi is restarting.',503)
            if path=='/healthz' and not post:return self.send_value({'ok':True})
            if path.startswith('/add/'):
                parts=path.split('/')
                if len(parts)<3 or parts[2]!=fixture.join_code or not fixture.state['lan']['open']:return self.error('Code expired.',401)
                if not post and len(parts)==3:return self.send_value("#!/bin/sh\nprintf '%s\\n' 'Mock command only; nothing was installed.'\n",mime='text/plain')
                if post and len(parts)==4 and parts[3]=='report':
                    if body.get('state') not in ('working','connected','failed') or not body.get('id'):return self.error('Invalid mock report.')
                    fixture.attempts[body['id']]={**body,'ip':'192.0.2.91'};return self.send_value({'ok':True})
                return self.error('Not found.',404)
            if self.server.lan:
                allowed={'/api/state','/api/countries','/api/display','/api/display/test','/api/qr.svg','/api/lab','/api/lab/join','/api/lab/scan','/api/lab/remove','/api/panel'}
                if path not in allowed:return self.error('Use the RackHUD screen for this setting.',403)
                if self.server.auth and f'rackhud_mock={fixture.join_code}' not in self.headers.get('Cookie','').split('; '):return self.error('code',401)
            if not post:return self.get_api(fixture,path,query)
            return self.post_api(fixture,path,body,host)

    def get_api(self,f,path,q):
        if path=='/api/state':
            state=copy.deepcopy(f.state);state['local']=not self.server.lan
            if self.server.lan:state['lan'].pop('code',None)
            return self.send_value(state)
        if path=='/api/countries': return self.send_value(COUNTRIES)
        if path=='/api/wifi':return self.send_value(dict(available=True,networks=[dict(ssid='Workshop',signal=82,secure=True,active=f.state['net']['ssid']=='Workshop'),dict(ssid='Guest network',signal=61,secure=False,active=False),dict(ssid='A very long Wi-Fi network name for a workshop',signal=45,secure=True,active=False)]))
        if path=='/api/qr.svg':
            try:return self.send_value(svg_qr(q.get('text',[''])[0]),mime='image/svg+xml')
            except ValueError as e:return self.error(str(e))
        if path=='/api/lab':return self.send_value(f.lab())
        if path=='/api/lab/join':return self.send_value(dict(**f.join(),attempts=list(f.attempts.values())))
        if path=='/api/lab/scan':return self.send_value(dict(running=bool(f.scan_at and time.time()-f.scan_at<3),found=[] if not f.scan_at or time.time()-f.scan_at<3 else [dict(ip='192.0.2.91',name='atlas',kind='proxmox',url='https://192.0.2.91:8006',added=False)]))
        if path=='/api/lab/admin':return self.send_value(dict(url='http://192.0.2.50:7655',user='rackhud',password='mock-only-not-a-real-password'))
        if path=='/api/panel':return self.send_value(dict(panel=f.state['panel'],firmwares=FIRMWARES))
        if path=='/api/update':return self.send_value(f.update)
        if path=='/api/kiosk/next':
            d=f.state['display'];mode='setup' if f.state['phase']=='setup' else d['mode']
            try:after=int(q.get('after',['0'])[0])
            except ValueError:return self.error('Invalid sequence.')
            return self.send_value(dict(seq=f.seq,events=[e for e in f.events if e['seq']>after],target=dict(mode=mode,url=d['url'] if mode=='url' else f'http://{self.headers["Host"]}/',idle_return=d['idle_return'],zoom=d['zoom'],pins=[])))
        if path=='/api/factory' and f.state['factory']:return self.send_value({'ok':True})
        return self.error('Not found.',404)

    def post_api(self,f,path,b,host):
        s=f.state
        if path=='/api/setup/account':
            name,pw=b.get('name',''),b.get('password','')
            if s['phase']!='setup' or not s['account']['needed']:return self.error('This Pi already has a login.')
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,31}',name) or name in ('root','pi','rackhud'):return self.error('Choose a different username.')
            if len(pw)<8:return self.error('Use 8 or more characters for the password.')
            f.pending=name
        elif path=='/api/setup/finish':
            reboot=s['account']['needed']
            if reboot and not f.pending:return self.error('Create a login before finishing.')
            if not s['display']['mode']:return self.error('Choose what this screen should show.')
            if reboot:
                s['account'].update(needed=False,name=f.pending)
                f.cut_from=time.time()+.35;f.cut_until=time.time()+f.restart_seconds
            s['phase']='ready'
            return self.send_value(dict(ok=True,reboot=reboot))
        elif path=='/api/system':
            country=next((x for x in COUNTRIES if x['code']==b.get('country',s['time']['country'])),None)
            if not country or ('timezone'in b and b['timezone'] not in country['zones']):return self.error('Choose a time zone in your country.')
            if 'country'in b:s['time']['country']=country['code']
            if 'timezone'in b:s['time']['tz']=b['timezone']
            if 'ssh'in b:s['ssh']['enabled']=bool(b['ssh'])
            if 'hostname'in b:s['device']['hostname']=b['hostname']
        elif path=='/api/wifi':
            if b.get('ssid')!='Guest network' and b.get('password')!='workshop-pass':return self.error('The Wi-Fi password was not accepted.')
            s['net']=network(True,b.get('ssid'))
        elif path=='/api/display':
            mode=b.get('mode')
            if mode not in ('monitor','url','desktop'):return self.error('Choose a display mode.')
            if mode=='url' and not self.url_ok(b.get('url')):return self.error('Enter a web address.')
            s['display'].update({k:v for k,v in b.items() if k in ('mode','url','idle_return','zoom')})
        elif path=='/api/display/test':
            url=b.get('url')
            if not self.url_ok(url):return self.error('Enter a web address.')
            cert=None;error=None;title='Workshop dashboard';code=200
            name=urlsplit(url).hostname
            if name=='cert.test':cert=dict(trusted=url in f.trusted,subject='CN=cert.test',sha256='0123456789ABCDEF'*4)
            if name=='login.test':code,title=401,'Sign in'
            if name in ('offline.test','wallboard.test') and not f.ready:code,title,error=0,None,'The page did not reply before the connection timed out. Check the address, and make sure the server running the dashboard is powered on and connected to the same network as RackHUD.'
            return self.send_value(dict(ok=code==200 and (not cert or cert['trusted']),status=code,final_url=url,title=title,error=error,cert=cert))
        elif path=='/api/display/trust':
            if b.get('sha256')!='0123456789ABCDEF'*4 or not self.url_ok(b.get('url')):return self.error('Certificate fingerprint changed. Test the page again.')
            f.trusted.add(b['url'])
        elif path=='/api/lan':
            if b.get('open'):f.open_lan(host)
            else:s['lan'].update(open=False,url=None,code=None,link=None,expires=None)
            return self.send_value(s['lan'])
        elif path=='/api/lab/join':
            if not s['net']['online']:return self.error('Connect to a network first.')
            f.open_lan(host);return self.send_value(f.join())
        elif path=='/api/lab/scan':f.scan_at=time.time()
        elif path=='/api/lab/remove':
            if b.get('id')=='self':return self.error('You cannot remove this Pi.')
            f.removed.add(b.get('id'))
        elif path=='/api/panel/flash':
            if not s['panel']['connected']:return self.error('Connect the small screen first.')
            if b.get('firmware') not in [x['id'] for x in FIRMWARES]:return self.error('No firmware with that name.')
            if f.flash_at:return self.error('Firmware is already installing.',409)
            f.flash_at=time.time();f.flash_id=b['firmware'];f.tick()
        elif path=='/api/panel/side':
            if b.get('side') not in ('left','right'):return self.error('Choose left or right.')
            s['panel']['side']=b['side']
        elif path=='/api/kiosk':
            if b.get('action') not in ('exit','menu','reload','home'):return self.error('Unknown kiosk action.')
            f.seq+=1;f.events.append(dict(seq=f.seq,action=b['action']))
        elif path=='/api/power':
            if b.get('action') not in ('reboot','poweroff'):return self.error('Unknown power action.')
            f.cut_from=time.time()+.35;f.cut_until=time.time()+f.restart_seconds if b['action']=='reboot' else float('inf')
        elif path=='/api/update/check':pass
        elif path=='/api/update':f.update_at=time.time();f.update['busy']=True
        elif path=='/api/factory' and s['factory']:pass
        else:return self.error('Not found.',404)
        return self.send_value({'ok':True})

    @staticmethod
    def url_ok(url):
        return isinstance(url,str) and urlsplit(url).scheme in ('http','https') and bool(urlsplit(url).hostname)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=7800)
    parser.add_argument('--scenario',choices=SCENARIOS,default='setup')
    parser.add_argument('--lan',action='store_true',help='Serve LAN mode instead of the local screen.')
    parser.add_argument('--require-code',action='store_true',help='In LAN mode, require the fixture code at /?c=K7QM.')
    parser.add_argument('--quiet',action='store_true')
    args=parser.parse_args()
    fixture=Fixture(args.scenario)
    with MockServer(('127.0.0.1',args.port),fixture,args.lan,args.require_code,args.quiet) as server:
        print(f'RackHUD mock: http://127.0.0.1:{server.server_port}/ ({args.scenario})',flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass


if __name__=='__main__': main()
