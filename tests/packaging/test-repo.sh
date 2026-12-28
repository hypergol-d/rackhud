#!/bin/bash
# Proves the update path without publishing anything: signs a repo of dummy packages, serves it
# the way hyprmini.com will (small files direct, packages through a redirect), then runs the real
# install script and an upgrade inside an emulated arm64 Debian container.
set -euo pipefail
cd "$(dirname "$0")/../../packaging"
T=$(mktemp -d "${TMPDIR:-/tmp}/repo-test.XXXXXX")
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$T"' EXIT
cp -r . "$T/packaging" && cp ../VERSION "$T/VERSION"
rm -rf "$T/packaging/out" "$T/packaging/pulse" && mkdir -p "$T/packaging/out"

mkdebs() { # version
  rm -rf "$T/s" && mkdir -p "$T/s"
  for p in rackhud rackhud-pulse; do
    mkdir -p "$T/s/$p/DEBIAN" "$T/s/$p/usr/share/$p"
    echo "$1" > "$T/s/$p/usr/share/$p/version"
    printf 'Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: t <t@t>\nDescription: dummy\n' \
      "$p" "$1" "$([ $p = rackhud ] && echo all || echo arm64)" > "$T/s/$p/DEBIAN/control"
  done
  sed -i '/^Architecture/a Depends: rackhud-pulse' "$T/s/rackhud/DEBIAN/control"
  mkdir -p "$T/s/rackhud/etc/apt/sources.list.d" "$T/s/rackhud/usr/share/keyrings"
  sed "s#https://hyprmini.com#http://127.0.0.1:8931#" rackhud.sources > "$T/s/rackhud/etc/apt/sources.list.d/rackhud.sources"
  cp keys/rackhud-archive-keyring.gpg "$T/s/rackhud/usr/share/keyrings/"
  echo /etc/apt/sources.list.d/rackhud.sources > "$T/s/rackhud/DEBIAN/conffiles"
  cp debian/make-debs.sh "$T/s/"
  rm -f "$T"/packaging/out/*.deb
  podman run --rm --platform linux/amd64 -v "$T/s:/s:ro" -v "$T/packaging/out:/out" docker.io/library/debian:trixie-slim sh /s/make-debs.sh >/dev/null
}

cat > "$T/serve.py" <<'PY'
import http.server, os, sys
root = sys.argv[1]
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=root, **k)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/rackhud/apt/pool/"):  # what the Worker does: send packages to the release host
            self.send_response(302); self.send_header("Location", "http://127.0.0.1:8931/github" + self.path[12:]); self.end_headers(); return
        self.path = self.path.replace("/github/", "/").replace("/rackhud/apt/", "/")
        super().do_GET()
http.server.ThreadingHTTPServer(("127.0.0.1", 8931), H).serve_forever()
PY
mkdebs 0.1.0; bash "$T/packaging/repo.sh" v0.1.0 | sed 's/^/  /'
python3 "$T/serve.py" "$T/packaging/out/repo" & sleep 1
sed "s#https://hyprmini.com#http://127.0.0.1:8931#" "$T/packaging/out/install" > "$T/install"
podman rm -f repo-test >/dev/null 2>&1 || true
podman run -d --name repo-test --network host --platform linux/arm64 -v "$T/install:/install:ro" -v "$PWD/../src/rackhud:/app/rackhud:ro" docker.io/library/debian:trixie-slim sleep 600 >/dev/null
x() { podman exec repo-test sh -c "$1"; }
echo "== refuses Lite"; x 'sh /install' && exit 1 || true
x 'ln -s /bin/true /usr/local/bin/labwc'
echo "== installs"; x 'cat /install | sh' | tail -3
x 'dpkg-query -W rackhud rackhud-pulse; cat /etc/apt/sources.list.d/rackhud.sources | tail -1; ls /usr/share/keyrings | grep rackhud'
mkdebs 0.1.1; bash "$T/packaging/repo.sh" v0.1.1 >/dev/null
# RackHUD's own code, exactly as the Software update page uses it. Never refresh the list by hand here.
x 'apt-get install -y -qq python3 >/dev/null 2>&1; mkdir -p /run/rackhud'
status='from rackhud import system; s = system.update_status("0.1.0"); print(s); '
py() { x "cd /app && PYTHONDONTWRITEBYTECODE=1 python3 -c '$1'"; }
echo "== the check finds the new version"
py "$status assert s[\"available\"] is None"
py 'from rackhud import priv; priv.check_updates()'
py "$status assert s[\"available\"] == \"0.1.1\" and s[\"checked\"] and not s[\"error\"]"
x 'ls /var/lib/apt/lists | grep -q debian.org'  # other sources keep their lists
echo "== upgrades"; py 'from rackhud import priv; priv.perform_update()'
py "$status assert s[\"available\"] is None and s[\"checked\"] and not s[\"error\"]"
x 'dpkg-query -W rackhud rackhud-pulse | tee /dev/stderr | grep -c "0.1.1$" | grep -qx 2'
echo "== rejects a tampered index"; sed -i 's/^Version: 0.1.1/Version: 9.9.9/' "$T/packaging/out/repo/dists/stable/main/binary-arm64/Packages"; gzip -9nkf "$T/packaging/out/repo/dists/stable/main/binary-arm64/Packages"
x 'rm -rf /var/lib/apt/lists/*; apt-get update 2>&1 | grep -E "^(E|W)|Hash|mismatch" | head -3; apt-cache policy rackhud | sed -n 2,3p'
podman rm -f repo-test >/dev/null
echo "REPO TEST DONE"
