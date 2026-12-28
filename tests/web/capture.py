#!/usr/bin/env python3
"""Run real Chromium flows and capture unscaled, exact-viewport PNGs."""
import base64
import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mock_server import Fixture, MockServer

SHOTS = Path(__file__).resolve().parent / 'shots'


def http(url, data=None, method=None, headers=None):
    hdr = dict(headers or {})
    if data is not None:hdr.update({'Content-Type':'application/json','X-RackHUD':'1'})
    r=Request(url,data=None if data is None else json.dumps(data).encode(),method=method,headers=hdr)
    try:
        with urlopen(r,timeout=18) as response:return json.load(response)
    except HTTPError as e:
        content=e.read().decode()
        raise AssertionError(f'{r.get_method()} {url}: {e.code} {content}') from e


def until(fn,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        answer=fn()
        if answer:return answer
        time.sleep(.08)
    raise AssertionError(f'Timed out after {seconds}s: {fn!r}')


@contextlib.contextmanager
def servers():
    fixture=Fixture('setup')
    local=MockServer(('127.0.0.1',0),fixture,quiet=True)
    lan=MockServer(('127.0.0.1',0),fixture,lan=True,auth=True,quiet=True)
    with local,lan:
        threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (local,lan)]
        for t in threads:t.start()
        try:yield f'http://127.0.0.1:{local.server_port}',f'http://127.0.0.1:{lan.server_port}'
        finally:
            for s in (local,lan):s.shutdown()
            for t in threads:t.join(timeout=3)


class Chrome:
    def __init__(self,origin,profile):
        self.origin=origin
        binary=os.environ.get('CHROMIUM') or shutil.which('chromium') or shutil.which('google-chrome-stable')
        self.id=http(origin+'/session',{'capabilities':{'alwaysMatch':{'browserName':'chrome','goog:loggingPrefs':{'browser':'ALL'},
            'goog:chromeOptions':{'binary':binary,'args':['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--disable-sync','--metrics-recording-only','--no-first-run','--no-default-browser-check','--remote-debugging-pipe',f'--user-data-dir={profile}']}}}})['value']['sessionId']
        self.size(1024,600)
        self.cdp('Emulation.setEmulatedMedia',{'features':[{'name':'prefers-reduced-motion','value':'reduce'}]})

    def call(self,path,data=None,method=None):return http(f'{self.origin}/session/{self.id}{path}',data,method)['value']
    def cdp(self,cmd,params=None):return self.call('/goog/cdp/execute',{'cmd':cmd,'params':params or {}})
    def exec(self,script,*args):return self.call('/execute/sync',dict(script=script,args=args))
    def open(self,url):self.call('/url',{'url':url})
    def close(self):self.call('',method='DELETE')
    def size(self,w,h):
        self.viewport=(w,h)
        self.cdp('Emulation.setDeviceMetricsOverride',dict(width=w,height=h,deviceScaleFactor=1,mobile=False))
    def wait(self,text):
        try:until(lambda:self.exec('return document.body.innerText.includes(arguments[0])',text))
        except AssertionError:raise AssertionError(f'Missing {text!r}; page is {self.exec("return document.body.innerText")!r}') from None
    def button(self,text):
        s='return [...document.querySelectorAll("button")].find(x=>x.innerText.trim()===arguments[0] && x.getClientRects().length && !x.disabled && (!document.querySelector("dialog[open]") || x.closest("dialog"))) ?? null'
        obj=until(lambda:self.exec(s,text))
        self.call('/element/'+obj['element-6066-11e4-a52e-4f735466cecf']+'/click',{})
    def element(self,selector):return until(lambda:self.exec('return document.querySelector(arguments[0])',selector))['element-6066-11e4-a52e-4f735466cecf']
    def fill(self,selector,text):
        elem=self.element(selector)
        self.call('/element/'+elem+'/clear',{})
        self.call('/element/'+elem+'/value',{'text':text})
    def select(self,selector,value):self.exec('const e=document.querySelector(arguments[0]);e.value=arguments[1];e.dispatchEvent(new Event("change",{bubbles:true}));',selector,value)
    def touch(self,selector):
        coords=self.exec('const e=document.querySelector(arguments[0]);e.scrollIntoView({block:"nearest"});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};',selector)
        self.cdp('Input.dispatchTouchEvent',dict(type='touchStart',touchPoints=[coords]));self.cdp('Input.dispatchTouchEvent',dict(type='touchEnd',touchPoints=[]))
    def touch_key(self,label):
        coords=self.exec('const b=[...document.querySelectorAll("#keyboard button")].find(x=>x.innerText===arguments[0]);const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};',label)
        self.cdp('Input.dispatchTouchEvent',dict(type='touchStart',touchPoints=[coords]));self.cdp('Input.dispatchTouchEvent',dict(type='touchEnd',touchPoints=[]))
    def key(self,key,code,vk):
        if key=='Enter':
            active=self.call('/element/active')['element-6066-11e4-a52e-4f735466cecf']
            self.call('/element/'+active+'/value',{'text':'\ue007'})
        else:
            for event in ('keyDown','keyUp'):self.cdp('Input.dispatchKeyEvent',dict(type=event,key=key,code=code,windowsVirtualKeyCode=vk))
    def shot(self,name):
        self.exec('return document.fonts.status');until(lambda:self.exec('return document.fonts.status==="loaded" && [...document.images].every(x=>x.complete)'))
        assert self.exec('return [...document.images].every(x=>x.naturalWidth>0)'),name+' has a broken image'
        report=self.exec('''const W=innerWidth,H=innerHeight;if(document.documentElement.scrollWidth>W+1)return ['page width',document.documentElement.scrollWidth];if(document.body.classList.contains('local')&&document.documentElement.scrollHeight>H+1)return ['page height',document.documentElement.scrollHeight];for(const x of document.querySelectorAll('button,input,select,.button')){if(x.classList.contains('clipboard')||x.closest('dialog:not([open])'))continue;const r=x.getBoundingClientRect();if(r.width&&r.height&&(r.height<55.5||r.width<55.5))return [x.outerHTML.slice(0,200),r.width,r.height]}return null;''')
        assert report is None,(name,report)
        data=base64.b64decode(self.cdp('Page.captureScreenshot',{'format':'png','fromSurface':True,'captureBeyondViewport':False})['data'])
        assert struct.unpack('>II',data[16:24])==self.viewport,name
        (SHOTS/f'{name}.png').write_bytes(data)
        print('PASS',name,flush=True)
    def clean(self):
        entries=self.call('/log',{'type':'browser'})
        issues=[x for x in entries if x['level']=='SEVERE' and ('javascript'==x['source'] or 'security'==x['source'] or 'Content Security Policy' in x['message'])]
        assert not issues,issues


def exercise(ch,base,lan):
    b=ch.button;s=ch.shot;w=ch.wait
    def scenario(name):
        http(base+'/__mock/scenario',{'scenario':name})
        ch.open(base+'/')
        if name in ('setup','existing','offline','panel-missing','panel-silent','flash-error'):w('Welcome to RackHUD')
    def region():
        w('Set your region');ch.element('#country');ch.select('#country','GB')
        assert ch.exec('return document.querySelector("#timezone").value')=='Europe/London'
        s('04-region');b('Continue')
    def existing_to_mode():
        b('Start');w('Connect to a network');assert not ch.exec('return Boolean(document.querySelector("#login-name"))');b('Continue');region()
    def side():
        chosen=lambda:ch.exec('return document.querySelector(".side[aria-pressed=true]")?.dataset.focus')
        until(lambda:chosen()=='side-left')  # the default
        b('Pi on the right');until(lambda:chosen()=='side-right')
        b('Pi on the left');until(lambda:chosen()=='side-left')
    def finish(reboot):
        side()
        b('Continue');w('Review and finish');b('Finish')
        if reboot:w('Restarting the Pi');s('10-restarting')
    def report(data):http(base+'/add/K7QM/report',data)

    scenario('setup');s('01-welcome')
    ch.exec('location.hash="menu"');w('Setup is not finished');s('18b-menu-setup')
    assert ch.exec('return [...document.querySelectorAll(".menu-grid button")].map(x=>x.innerText.trim())')==['Restart','Shut down']
    b('Restart');w('Restart this Pi?');b('Restart');w('Restarting the Pi')
    until(lambda:ch.exec('return document.body.innerText.includes("Welcome to RackHUD")'),45)
    # Verify physical-keyboard navigation before switching to touch.
    ch.key('Tab','Tab',9);assert ch.exec('return document.activeElement.innerText')=='Start'
    ch.key('Enter','Enter',13);w('Create a login');s('02-login')
    b('Continue');w('Start the username with a lowercase');s('02b-login-validation')
    for field,value in (('#login-name','operator'),('#login-password','Secret9!'),('#login-repeat','Secret9!')):
        ch.touch(field);until(lambda:ch.exec('return !document.querySelector("#keyboard").hidden'))
        geom=ch.exec('const a=document.querySelector(arguments[0]).getBoundingClientRect(),b=document.querySelector("#keyboard").getBoundingClientRect();return [a.top,a.bottom,b.top]',field)
        assert geom[0]>=55 and geom[1]<=geom[2],geom
        for letter in value:
            if letter=='!':ch.touch_key('Symbols');ch.touch_key('!');ch.touch_key('Done');break
            if letter.isupper():ch.touch_key('Shift')
            ch.touch_key(letter)
        if field=='#login-name':s('02c-keyboard-letters');ch.touch_key('Done')
        if field=='#login-password':
            ch.touch(field);ch.touch_key('Show');assert ch.exec('return document.querySelector("#login-password").type')=='text';ch.touch_key('Hide');ch.touch_key('Symbols');s('02d-keyboard-symbols');ch.key('Escape','Escape',27)
        assert ch.exec('return document.querySelector(arguments[0]).value',field)==value
    b('Continue');w('Wired connection ready');s('03-network-wired');b('Continue');region()
    w('What should this screen show?');s('05-display-choice');b('Monitor my homelab\nSee systems, guests, storage and alerts.');b('Continue');w('curl -fsSL');s('06a-join-empty')
    report(dict(id='working',name='atlas',kind='proxmox',state='working',detail='Creating a read-only user'))
    report(dict(id='added',name='basement-storage',kind='linux',state='connected',detail='Monitoring is active'))
    report(dict(id='failed',name='another-system-with-a-very-long-name',kind='synology',state='failed',detail='Could not start the monitoring agent. Make sure the system can reach RackHUD, then open its terminal and run the command again.'))
    w('Creating a read-only user');s('06b-join-live')
    http(base+'/__mock/control',{'expire':True});w('M8WT')
    b('Continue');w('Small screen connected');side();s('08-panel-connected');b('Continue');w('Review and finish');s('09-summary');b('Finish');w('Restarting the Pi');s('10-restarting');w('All systems normal')

    scenario('existing');existing_to_mode();b('A page I already have\nKeep a dashboard or other web page on screen.');b('Continue');w('Set the page address');s('07a-page-address')
    ch.touch('#page-url');until(lambda:ch.exec('return !document.querySelector("#keyboard").hidden'));s('07b-page-keyboard');ch.touch_key('/');ch.touch_key('.');ch.touch_key(':');ch.touch_key('-');ch.touch_key(',');assert ch.exec('return document.querySelector("#page-url").value')=='/.:-,';ch.touch_key('Done')
    for url,text,shot in [('http://offline.test/dashboard','Not reachable','07c-page-unreachable'),('http://login.test/','Sign-in likely','07d-page-sign-in'),('https://cert.test/','Certificate not trusted','07e-page-certificate')]:
        ch.fill('#page-url',url);b('Test');w(text);s(shot)
    b('Trust this certificate');w('Certificate trusted for this address');s('07f-page-trusted');b('Test');w('Reachable');s('07g-page-reachable')
    ch.fill('#page-url','http://wallboard.test/board');ch.fill('#idle-return','90');ch.select('#page-zoom','1.25');b('Continue');w('Small screen connected');finish(False);w('Waiting for wallboard.test');s('11-holding')
    ch.cdp('Network.enable');ch.cdp('Network.setBlockedURLs',{'urls':['*wallboard.test*']});http(base+'/__mock/control',{'reachable':True});until(lambda:'wallboard.test' in ch.call('/url'));ch.cdp('Network.setBlockedURLs',{'urls':[]})

    scenario('offline');b('Start');w('Create a login');ch.fill('#login-name','operator');ch.fill('#login-password','passphrase');ch.fill('#login-repeat','passphrase');b('Continue');w('Not connected');s('03b-network-offline');b('Find Wi-Fi networks');w('Workshop');s('03c-network-wifi-list');b('Workshop\nSecured · 82%');w('Password for Workshop');s('03d-network-wifi-password');ch.fill('#wifi-password','wrong-pass');b('Connect');w('The Wi-Fi password was not accepted');s('03e-network-wifi-error');ch.fill('#wifi-password','workshop-pass');b('Connect');w('Wi-Fi connected');s('03f-network-wifi-connected');b('Continue');region();b('Just the desktop\nUse Raspberry Pi OS without a full-screen app.');b('Continue');w('Small screen connected');finish(True);w('Desktop selected');s('12-desktop');b('Exit to desktop');until(lambda:[x['action'] for x in http(base+'/api/kiosk/next?after=0&timeout=0')['events']][-1:]==['exit'])

    scenario('existing');existing_to_mode();b('Monitor my homelab\nSee systems, guests, storage and alerts.');b('Continue');w('curl -fsSL');b('Continue');w('Small screen connected');finish(False);w('All systems normal');s('13-home-self')
    for name,heading,shot in [('home','1 system down','14-home-four'),('dense','1 system down','15-home-dense'),('stale','Monitoring data is stale','16-home-stale'),('lab-error','Monitoring unavailable','17-home-lab-error')]:
        scenario(name);w(heading);s(shot)
        if name=='dense':
            data=http(base+'/api/lab');assert tuple(len(data[x]) for x in ('hosts','guests','storage'))==(12,60,20)
            assert ch.exec('return document.querySelector(".host-list").scrollHeight>document.querySelector(".host-list").clientHeight')
            ch.call('/element/'+ch.element('.host')+'/click',{})
            w('System detail');s('15b-host-detail');ch.key('Escape','Escape',27);w('Lab overview')
    scenario('home');w('1 system down');http(base+'/__mock/control',{'drop':4});w('Reconnecting');s('17b-reconnecting');until(lambda:ch.exec('return document.querySelector("#connection").hidden'))

    scenario('factory');w('Lab overview');ch.exec('location.hash="menu"');w('Add or remove systems');s('18-menu');assert ch.exec('return document.querySelector(arguments[0])!==null','a[href="/factory.html"]')
    b('Add or remove systems');w('curl -fsSL');s('19-menu-systems');b('Scan network');w('Found on the network');w('atlas · Proxmox');s('19b-menu-scan');
    ch.call('/element/'+ch.element('button[aria-label="Remove atlas"]')+'/click',{});w('Remove atlas?');s('19c-remove-confirm');b('Remove');until(lambda:not any(x['name']=='atlas' for x in http(base+'/api/lab')['hosts']));b('Back to menu')
    for label,shot in [('What this screen shows','20-menu-display'),('Small screen','21-menu-panel'),('Network and region','22-menu-network'),('Software update','23-menu-update'),('Full monitoring app','24-menu-admin'),('About','25-menu-about')]:
        b(label)
        if label=='Small screen':w('Live stats')
        if label=='Network and region':w('Region and SSH');until(lambda:ch.exec('return Boolean(document.querySelector("#country"))'))
        if label=='Software update':w('Install update')
        if label=='Full monitoring app':w('Reveal password')
        s(shot)
        if label=='Software update':
            b('Install update');w('Keep the Pi powered on until the update finishes');s('23b-update-confirm');b('Install update');w('Installing update');s('23c-update-progress');w('You have the latest version')
        if label=='Full monitoring app':b('Reveal password');w('mock-only-not-a-real-password');s('24b-menu-admin-reveal');b('Hide password')
        b('Back to menu')
    b('Restart');w('Restart this Pi?');s('26-restart-confirm');b('Cancel');b('Shut down');w('Shut down this Pi?');s('27-shutdown-confirm');b('Cancel');ch.key('Escape','Escape',27);w('Lab overview')

    for name,expected,shot in [('panel-missing','No small screen detected','08b-panel-missing'),('panel-silent','Small screen is not answering','08c-panel-silent'),('flash-error','Small screen is not answering','08c-panel-silent')]:
        scenario(name);b('Start');ch.fill('#login-name','operator');ch.fill('#login-password','passphrase');ch.fill('#login-repeat','passphrase');b('Continue');w('Wired connection ready');b('Continue');region();b('Just the desktop\nUse Raspberry Pi OS without a full-screen app.');b('Continue');w(expected)
        if name!='flash-error':s(shot)
        if name!='panel-missing':
            b('Install firmware');w('Install firmware?');s('08d-flash-confirm');b('Install firmware');w('Installing firmware');s('08e-flash-progress');w('Small screen connected' if name=='panel-silent' else 'The small screen did not respond after flashing.');s('08f-flash-complete' if name=='panel-silent' else '08g-flash-error')

    http(base+'/__mock/scenario',{'scenario':'dense'})
    ch.cdp('Page.addScriptToEvaluateOnNewDocument',{'source':'Object.defineProperty(navigator,"clipboard",{value:undefined,configurable:true});'});
    for width,height,label in ((390,844,'phone'),(1440,900,'laptop'),(360,800,'min')):
        ch.size(width,height);ch.cdp('Network.clearBrowserCookies');ch.open(lan+'/');w('Enter the RackHUD code');s(f'30-{label}-code');ch.fill('#access-code','K7QM');b('Connect');w('curl -fsSL');s(f'31-{label}-join');
        b('Copy');w('Copied')
        b('Status');w('1 system down');s(f'32-{label}-status');b('Page URL');w('Choose a page');s(f'33-{label}-page');ch.fill('#page-url','https://cert.test/');b('Test');w('Certificates can be trusted only on the RackHUD screen.');s(f'34-{label}-certificate');assert not ch.exec('return [...document.querySelectorAll("button")].some(x=>x.innerText.includes("Trust this certificate"))');b('Save page');w('Page settings saved.')
    ch.clean()


def main():
    SHOTS.mkdir(exist_ok=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    origin=f'http://127.0.0.1:{port}'
    with tempfile.TemporaryDirectory(prefix='rackhud-browser-') as profile:
        driver=subprocess.Popen(['chromedriver',f'--port={port}'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def started():
            try:return http(origin+'/status')['value']['ready']
            except OSError:return False
        try:
            until(started)
            with servers() as (base,lan):
                ch=Chrome(origin,profile)
                try:exercise(ch,base,lan)
                finally:ch.close()
        finally:
            driver.terminate();driver.wait(timeout=10)


if __name__=='__main__':main()
