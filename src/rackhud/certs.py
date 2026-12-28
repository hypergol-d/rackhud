# Copyright (c) 2026 HyprMini
"""Bounded URL preview and exact-certificate SPKI pin extraction."""
import base64
import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import queue
import re
import socket
import ssl
import subprocess
import threading
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

DNS_SLOTS = threading.BoundedSemaphore(4)
REDIRECTS = {301, 302, 303, 307, 308}


class DisplayError(Exception):
    pass


def url_parts(url):
    if (not isinstance(url, str) or not 1 <= len(url) <= 2048 or '\\' in url
            or any(ord(c) <= 32 or 127 <= ord(c) <= 159 or 0xd800 <= ord(c) <= 0xdfff for c in url)):
        raise DisplayError('Enter a valid HTTP or HTTPS URL.')
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.port == 0 or '%' in parsed.netloc):
            raise ValueError('invalid URL')
        host = parsed.hostname.encode('idna').decode('ascii')
        if ':' not in host and not re.fullmatch(r'[a-zA-Z0-9_.-]+', host):
            raise ValueError('invalid host')
    except (UnicodeError, ValueError):
        raise DisplayError('Enter a valid HTTP or HTTPS URL without a username or password.') from None
    return parsed, host


def origin(url):
    parsed, host = url_parts(url)
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    return f'{parsed.scheme}://{host.lower()}:{port}'


def public_cert(der, trusted):
    try:
        subject = subprocess.run(['openssl', 'x509', '-inform', 'DER', '-noout', '-subject'], input=der,
                                 check=True, capture_output=True, timeout=2).stdout.decode('utf-8', 'replace')
        pem = subprocess.run(['openssl', 'x509', '-inform', 'DER', '-noout', '-pubkey'], input=der,
                             check=True, capture_output=True, timeout=2).stdout
        key = subprocess.run(['openssl', 'pkey', '-pubin', '-outform', 'DER'], input=pem,
                             check=True, capture_output=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        raise DisplayError('Could not read the site certificate.') from None
    pin = base64.b64encode(hashlib.sha256(key).digest()).decode('ascii')
    facts = dict(trusted=trusted, subject=subject.strip().removeprefix('subject=').strip(),
                 sha256=hashlib.sha256(der).hexdigest())
    return facts, pin


class Title(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside, self.done = False, False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'title' and not self.done:
            self.inside = True

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'title':
            self.inside, self.done = False, True

    def title(self):
        return ' '.join(''.join(self.parts).split())[:256] or None


def remaining(end):
    delay = end - time.monotonic()
    if delay <= 0:
        raise TimeoutError
    return delay


def resolve(host, port, end):
    if not DNS_SLOTS.acquire(blocking=False):
        raise DisplayError('Too many URL checks are running. Try again shortly.')
    result = queue.Queue(maxsize=1)

    def worker():
        try:
            result.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except OSError as exc:
            result.put(exc)
        finally:
            DNS_SLOTS.release()

    threading.Thread(target=worker, daemon=True, name='rackhud-dns').start()
    try:
        addresses = result.get(timeout=remaining(end))
    except queue.Empty:
        raise TimeoutError from None
    if isinstance(addresses, OSError):
        raise addresses
    return addresses


def allowed_ip(value, local, owned):
    addr = ipaddress.ip_address(value)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if addr.is_unspecified or addr.is_multicast or addr.is_link_local or str(addr) == '255.255.255.255':
        return False
    return local or not (addr.is_loopback or str(addr) in owned)


def abort(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def fetch_step(url, *, local, owned, end):
    parsed, host = url_parts(url)
    tls = parsed.scheme == 'https'
    port = parsed.port or (443 if tls else 80)
    path = quote(parsed.path or '/', safe="/%:!$&'()*+,;=@-._~")
    if parsed.query:
        path += '?' + quote(parsed.query, safe="/?%:!$&'()*+,;=@-._~")
    addresses = [a for a in resolve(host, port, end) if allowed_ip(a[4][0], local, owned)]
    if not addresses:
        raise DisplayError('That address is not available for a page check.')
    failure = None
    for family, kind, proto, _, address in addresses[:8]:
        trusted = True
        while True:
            conn = http.client.HTTPConnection(host, port)
            sock = socket.socket(family, kind, proto)
            timer = None
            try:
                sock.settimeout(min(2.5, remaining(end)))
                sock.connect(address)
                if tls:
                    config = ssl.create_default_context() if trusted else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    if not trusted:
                        config.check_hostname = False
                        config.verify_mode = ssl.CERT_NONE
                    sock.settimeout(min(2.5, remaining(end)))
                    sock = config.wrap_socket(sock, server_hostname=host)
                der = sock.getpeercert(binary_form=True) if tls else None
                sock.settimeout(min(2.5, remaining(end)))
                timer = threading.Timer(remaining(end), abort, (sock,))
                timer.daemon = True
                timer.start()
                # Only use the exact resolved address above; never follow redirects or use a proxy implicitly.
                conn.sock = sock
                conn.request('GET', path, headers={'Host': parsed.netloc.encode('idna').decode('ascii'),
                                                   'Connection': 'close', 'Accept': 'text/html,*/*;q=0.1',
                                                   'User-Agent': 'RackHUD page check'})
                response = conn.getresponse()
                location = response.getheader('Location') if response.status in REDIRECTS else None
                title = None
                if not location and response.headers.get_content_type() in ('text/html', 'application/xhtml+xml'):
                    parser = Title()
                    data = response.read(96 * 1024)
                    encoding = response.headers.get_content_charset() or 'utf-8'
                    try:
                        decoded = data.decode(encoding, 'replace')
                    except (LookupError, UnicodeError, ValueError):
                        decoded = data.decode('utf-8', 'replace')
                    parser.feed(decoded)
                    title = parser.title()
                return response.status, location, title, der, trusted
            except ssl.SSLCertVerificationError as exc:
                if trusted:
                    trusted = False
                    continue
                failure = exc
            except (OSError, http.client.HTTPException) as exc:
                failure = exc
            finally:
                if timer:
                    timer.cancel()
                conn.close()
                sock.close()
            break
    raise failure if failure is not None else OSError('Could not connect')


def inspect(url, *, local, owned=()):
    """Return (public response, SPKI hash); no response content besides the title."""
    url_parts(url)
    current = url
    end = time.monotonic() + 6
    answer = dict(ok=False, status=None, final_url=url, title=None, error=None, cert=None)
    try:
        for count in range(5):
            status, location, title, der, trusted = fetch_step(current, local=local, owned=owned, end=end)
            answer.update(status=status, final_url=current, title=title)
            if location:
                if count == 4:
                    raise DisplayError('This page redirects too many times.')
                current = urljoin(current, location)
                continue
            pin = None
            if der:
                answer['cert'], pin = public_cert(der, trusted)
            if not 200 <= status < 400:
                answer['error'] = f'The page returned HTTP {status}.'
            elif der and not trusted:
                answer['error'] = 'The site certificate is not trusted by the system.'
            else:
                answer['ok'] = True
            return answer, pin
    except DisplayError as exc:
        answer['error'] = str(exc)
    except (socket.timeout, TimeoutError):
        answer['error'] = 'The page took too long to answer.'
    except (OSError, ValueError, http.client.HTTPException):
        answer['error'] = 'Could not reach that page. Check the address and network.'
    return answer, None


def fingerprint(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[0-9a-fA-F]{64}|(?:[0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2})', value):
        raise DisplayError('Enter a valid SHA-256 certificate fingerprint.')
    return value.replace(':', '').lower()
