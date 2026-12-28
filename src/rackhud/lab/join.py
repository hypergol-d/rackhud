"""Build a private, noninteractive wrapper for the pinned Pulse installers."""

import re
from shlex import quote
from urllib.parse import urlsplit


def origins(base_url, engine, default_port=7655):
    base = urlsplit(base_url)
    if (base.scheme not in ('http', 'https') or not base.hostname or base.username or base.password
            or base.path not in ('', '/') or base.query or base.fragment
            or not re.fullmatch(r'[A-Za-z0-9.:\[\]-]+(?::[0-9]+)?', base.netloc)):
        raise ValueError('Invalid RackHUD address')
    host = f'[{base.hostname}]' if ':' in base.hostname else base.hostname
    port = urlsplit(engine).port or default_port
    return f'{base.scheme}://{base.netloc}', f'{urlsplit(engine).scheme}://{host}:{port}'


def patch_pve(script):
    """Keep the release's registration code, remove optional prompts and extra ACLs.

    Match audited v6.11.1 anchors; fail closed if upstream changes the script.
    """
    if not script.startswith('#!/bin/bash\n') or len(script) > 150_000:
        raise ValueError('Unexpected Pulse setup script')
    substitutions = [
        (r'(?m)^SSH_SENSORS_PUBLIC_KEY="[^"\n]*"$', 'SSH_SENSORS_PUBLIC_KEY=""'),
        (r'(?m)^configure_pve_pulse_monitor_role "\$TOKEN_CREATED"$', ': # PVEAuditor only'),
        (r'(?ms)^    # Read from terminal, not from stdin \(which is the piped script\)\n.*?^    fi\n', '    REPLY=n\n'),
    ]
    for pattern, replacement in substitutions:
        script, count = re.subn(pattern, replacement, script)
        if count != 1:
            raise ValueError('Pulse setup script changed')
    if '\nRACKHUD_PVE_EOF\n' in script:
        raise ValueError('Invalid setup script')
    return script.rstrip() + '\n'


WRAPPER = r'''
set +xv
set -eu
umask 077
note=
name=$(hostname 2>/dev/null | LC_ALL=C tr -cd 'A-Za-z0-9._-' | cut -c1-80)
name=${name:-unknown}
kind=linux
command -v pveversion >/dev/null 2>&1 && kind=proxmox
if [ "$kind" = linux ]; then
    if [ -f /etc/unraid-version ]; then kind=unraid
    elif [ -d /usr/syno ] && [ -f /etc/VERSION ]; then kind=synology
    fi
fi
report() {
    # The detail strings below are fixed and hostname was restricted above.
    printf '{"id":"%s","name":"%s","kind":"%s","state":"%s","detail":"%s"}' \
        "$attempt" "$name" "$kind" "$1" "$2" |
        curl -q -fsS --noproxy '*' --connect-timeout 3 --max-time 6 -o /dev/null -X POST \
            -H 'Content-Type: application/json' -H 'X-RackHUD: 1' --data-binary @- "$report_url" || :
}
fail() { printf '%s\n' "$1" >&2; report failed "$1"; exit 1; }
command -v curl >/dev/null 2>&1 || { echo 'Install curl, then run the join command again.' >&2; exit 1; }
[ "$(id -u)" = 0 ] || fail 'Run the join command as root or with working sudo access.'
[ "$(uname -s)" = Linux ] || fail "This system can't be added this way yet. Nothing was changed."
if [ "$kind" = linux ]; then
    if [ -e /etc/truenas-release ] || [ -d /data/freenas-v1.db ] || [ -f /data/freenas-v1.db ]; then
        fail 'TrueNAS uses an API key instead of this command. Steps: hyprmini.com/rackhud/start#truenas. Nothing was changed.'
    fi
    if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
        fail "This system doesn't use systemd, so it can't be added this way. Nothing was changed."
    fi
fi
command -v bash >/dev/null 2>&1 || fail 'Install Bash, then run the join command again.'
if [ "$kind" = proxmox ]; then
    command -v pveum >/dev/null 2>&1 || fail 'Run this on a Proxmox VE node with pveum.'
else
    command -v ssh-keygen >/dev/null 2>&1 || fail 'Install the OpenSSH client so the download can be verified, then try again.'
fi
install_agent() {
    curl -q -fsS --noproxy '*' --connect-timeout 5 --max-time 30 "$pulse_url/install.sh" -o "$scratch/install.sh" &&
        bash --noprofile --norc "$scratch/install.sh" --url "$pulse_url" --token-file "$scratch/agent-token" \
            --non-interactive --command-authority monitoring-only "$@" </dev/null
}
scratch=$(mktemp -d /tmp/rackhud-join.XXXXXXXX) || fail 'Could not create a private temporary directory.'
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
chmod 700 "$scratch"
if [ "$kind" = proxmox ]; then
    [ -n "$pve_token" ] || fail 'RackHUD could not prepare Proxmox setup. Make a new join command and try again.'
    report working 'Creating a read-only Proxmox user and token.'
    echo 'Adding Proxmox VE to RackHUD with a read-only user. No SSH key will be installed.'
    printf '%s\n' "$pve_token" > "$scratch/setup-token"
    printf '%s\n' "$agent_token" > "$scratch/agent-token"
    unset pve_token agent_token
    write_pve > "$scratch/pve.sh"
    # Upstream can print credentials on failure; discard that output rather than leak it.
    if ! PULSE_SETUP_ACTION=1 PULSE_SETUP_TOKEN_FILE="$scratch/setup-token" \
        bash --noprofile --norc "$scratch/pve.sh" </dev/null >/dev/null 2>&1; then
        echo 'To remove the partial setup: pveum user delete pulse-monitor@pve' >&2
        fail 'Proxmox was not added. Check that RackHUD can reach this computer on port 8006, then try again.'
    fi
    # Proxmox's API has no temperatures, so a small agent sends them. It runs as its own user, not root.
    # Without it the node still works, so nothing below is fatal. Never take over somebody else's agent.
    undo='pveum user delete pulse-monitor@pve'
    marker=/etc/pulse-agent/rackhud
    if [ -e /etc/systemd/system/pulse-agent.service ] && [ ! -e "$marker" ]; then
        note='Added. Temperature is not shown, because this computer already runs a Pulse agent for another server.'
    else
        report working 'Installing the temperature agent.'
        echo 'Installing a small agent for temperatures. It runs as its own user, with remote commands off.'
        if [ -s "$scratch/agent-token" ] && command -v ssh-keygen >/dev/null 2>&1 &&
            install_agent --least-privilege --disable-proxmox --disable-docker --disable-kubernetes >"$scratch/agent.log" 2>&1; then
            mkdir -p /etc/pulse-agent && : > "$marker"
            undo="systemctl disable --now pulse-agent; rm -rf /etc/systemd/system/pulse-agent.service /usr/local/bin/pulse-agent /var/lib/pulse-agent /etc/pulse-agent; systemctl daemon-reload; userdel pulse-agent; $undo"
        else
            note='Added, but the temperature agent did not install. Run the join command again to retry.'
        fi
    fi
    [ -z "$note" ] || printf '%s\n' "$note"
    echo "To undo: remove this system in RackHUD, then run this here: $undo"
else
    [ -n "$agent_token" ] || fail 'RackHUD monitoring is not ready yet. Try again shortly.'
    report working 'Installing the monitoring-only agent.'
    echo 'Installing the monitoring agent. Remote commands will stay off.'
    printf '%s\n' "$agent_token" > "$scratch/agent-token"
    unset pve_token agent_token
    set --
    if [ -S /var/run/docker.sock ] || command -v docker >/dev/null 2>&1; then set -- "$@" --enable-docker; fi
    root_cmd=
    command -v sudo >/dev/null 2>&1 && root_cmd='sudo '
    undo="curl -fsSL $pulse_url/install.sh | ${root_cmd}bash -s -- --uninstall"
    if ! install_agent "$@"; then
        printf 'To remove the partial install: %s\n' "$undo" >&2
        fail 'The monitoring agent did not install. Check the messages above, then try again.'
    fi
    printf 'To undo (also removes it from RackHUD), run this here: %s\n' "$undo"
    if [ "$kind" = linux ]; then
        printf 'If RackHUD is offline or you already removed it there, run this instead: %s\n' \
            "${root_cmd}sh -c 'systemctl disable --now pulse-agent; rm -rf /etc/systemd/system/pulse-agent.service /usr/local/bin/pulse-agent /var/lib/pulse-agent; systemctl daemon-reload'"
    fi
fi
report connected "${note:-Monitoring is set up.}"
echo 'Monitoring is set up. Readings may take a moment to appear.'
'''


def render(attempt, report_url, pulse_url, agent_token='', pve_token='', pve_script=''):
    values = {'attempt': attempt, 'report_url': report_url, 'pulse_url': pulse_url,
              'agent_token': agent_token, 'pve_token': pve_token}
    payload = ''.join(f'{key}={quote(value)}\n' for key, value in values.items())
    payload += "write_pve() { cat <<'RACKHUD_PVE_EOF'\n" + pve_script + "RACKHUD_PVE_EOF\n}\n"
    payload += WRAPPER
    sep = 'RACKHUD_JOIN_PAYLOAD_EOF'
    if f'\n{sep}\n' in payload:
        raise ValueError('Unexpected Pulse setup payload')
    return f'''#!/bin/sh
# RackHUD monitoring setup. The complete payload is read before execution.
{{
set +xv
if [ "$(id -u)" = 0 ]; then set -- sh -s
elif command -v sudo >/dev/null 2>&1; then set -- sudo -- sh -s
else echo 'Run the join command as root or install sudo.' >&2; exit 1
fi
"$@" <<'{sep}'
{payload}{sep}
exit "$?"
}}
'''
