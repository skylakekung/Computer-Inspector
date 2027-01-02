#!/bin/bash
# blocked websites on this Linux PC or Mac (DNS only): while the website filter of the server answers, all
# lookups go to it; while it does not, this computer uses its own DNS as before. run once as root:
#   sudo bash web-filter.sh --server 192.168.1.20
#   sudo bash web-filter.sh --undo
#   bash web-filter.sh --check --server 192.168.1.20     only asks whether the filter answers
# --strict: without the server no website opens
# a service looks every 10 seconds. when the server has another address, it takes the one that the helper of
# this computer found (README "Blocked websites"). Linux: nftables, whatever looks names up there. macOS: the
# DNS servers of every network service; the ones it had before come back. Windows: web-filter.ps1
set -u
server= strict= mode=install
while [ $# -gt 0 ]; do
  case $1 in
    --server) [ $# -ge 2 ] || { echo "$1 needs a value"; exit 1; }; server=$2; shift;;
    --strict) strict=1;;
    --undo) mode=undo;; --check) mode=check;; --watch) mode=watch;; --off) mode=off;;
    -h|--help) sed -n '2,11p' "$0"; exit 0;;
    *) echo "Unknown: $1"; exit 1;;
  esac
  shift
done
R=${CI_ROOT:-}                               # another root folder, for tests/web_script_test.py
every=${CI_EVERY:-10}
mac=; [ "$(uname)" = Darwin ] && mac=1
if [ $mac ]; then dir=$R/Library/ComputerInspector; unit=$R/Library/LaunchDaemons/computer-inspector-web-filter.plist
else dir=$R/opt/computer-inspector; unit=$R/etc/systemd/system/computer-inspector-web-filter.service; fi
me=$dir/web-filter.sh; before=$dir/web-filter.dns; made=$dir/web-filter.made
T=computer_inspector_web

is_ip() {
  [[ $1 =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  local n; for n in "${BASH_REMATCH[@]:1}"; do [ "$((10#$n))" -le 255 ] || return 1; done
}
# this computer itself: the server would ask itself
own() { case $1 in 127.*|0.*) return 0;; esac; if [ $mac ]; then ifconfig; else ip -4 addr; fi 2>/dev/null | grep -qE "inet ${1//./\\.}[ /]"; }

# the answer of a dns server to a question, in hex. $1 address, $2 the name as it is sent
ask() {
  (
    exec 3<>"/dev/udp/$1/53" || exit 0
    printf '\xC1\x57\1\0\0\1\0\0\0\0\0\0'"$2"'\0\0\1\0\1' >&3
    { dd bs=512 count=1 <&3 & p=$!; { sleep 3; kill $p; } >/dev/null 2>&1 & w=$!; wait $p; kill $w; } 2>/dev/null | od -An -v -tx1 | tr -d ' \n'
  ) 2>/dev/null
}
# only the filter says that this name does not exist; any other dns server, like a router, has an address for it
filter() {
  own "$1" && return 1
  local a i r=1
  asks add "$1"
  for i in 1 2; do
    a=$(ask "$1" '\023use-application-dns\3net')
    [ "${a:0:4}" = c157 ] && { [ "${a:7:1}" = 3 ] && r=0; break; }
  done
  asks delete "$1"
  return $r
}
# while lookups are sent on to the server, the question whether another address is the server goes through
asks() { [ $mac ] || nft "$1" element ip $T asked "{ $2 }" 2>/dev/null; }
# and looks other names up
passes() {
  local a i r=1
  asks add "$1"
  for i in 1 2 3; do a=$(ask "$1" '\7example\3com'); [ "${a:0:4}" = c157 ] && [ "${a:7:1}" = 0 ] && [ "${a:12:4}" != 0000 ] && { r=0; break; }; done
  asks delete "$1"
  return $r
}

services() { networksetup -listnetworkserviceorder | sed -n -e '/^([0-9*]*) /{s/^([0-9*]*) //;h;}' -e '/Device: [^)]/{g;p;}'; }   # no vpn: those have no device
flush() {
  if [ $mac ]; then dscacheutil -flushcache; killall -HUP mDNSResponder
  else command -v resolvectl && resolvectl flush-caches; command -v nscd && nscd -i hosts; fi >/dev/null 2>&1
  return 0
}
on() {                                       # $1: the server
  if [ $mac ]; then
    local s old
    while IFS= read -r s; do
      old=$(networksetup -getdnsservers "$s" 2>/dev/null | tr '\n' ' ') || continue
      [ "$old" = "$1 " ] && continue
      # what it had before, once: kept until it is put back
      if ! cut -f1 "$before" 2>/dev/null | grep -qxF -- "$s"; then
        case $old in *[!0-9a-fA-F:.\ ]*) old=empty;; esac
        printf '%s\t%s\n' "$s" "$old" >>"$before"
      fi
      networksetup -setdnsservers "$s" "$1" >/dev/null 2>&1
    done < <(services)
    return 0
  fi
  nft -f - <<X
table ip $T
delete table ip $T
table ip $T {
  set asked { type ipv4_addr; }
  chain out {
    type nat hook output priority -100; policy accept;
    ip daddr { 127.0.0.0/8, $1 } accept
    meta skuid 0 ip daddr @asked accept
    meta l4proto { tcp, udp } th dport 53 dnat to $1
  }
  chain post {
    type nat hook postrouting priority 100; policy accept;
    ip daddr $1 meta l4proto { tcp, udp } th dport 53 ct status dnat masquerade
  }
}
table inet ${T}_no
delete table inet ${T}_no
table inet ${T}_no {
  chain out {
    type filter hook output priority 0; policy accept;
    oif lo accept
    meta nfproto ipv6 meta l4proto { tcp, udp } th dport 53 reject
    meta l4proto { tcp, udp } th dport 853 reject
  }
}
X
}
off() {
  if [ $mac ]; then
    [ -f "$before" ] || return 0
    local s old now; now=$(services)
    while IFS=$'\t' read -r s old; do
      # shellcheck disable=SC2086
      grep -qxF -- "$s" <<<"$now" && networksetup -setdnsservers "$s" $old >/dev/null 2>&1
    done <"$before"
    rm -f "$before"
  else
    nft delete table ip $T 2>/dev/null; nft delete table inet ${T}_no 2>/dev/null
  fi
  flush
}

# an address that the server had once may belong to something else now: every one is asked first
find_server() {
  local a k=$dir/helper.key.server
  for a in "$at" "$server" "$( [ -r "$k" ] && head -n 1 "$k" | cut -d: -f1 )"; do is_ip "$a" && filter "$a" && { at=$a; return 0; }; done
  return 1
}
watch() {
  local using= miss=0 was
  at=$server
  trap 'off; exit 0' TERM INT
  # strict: closed from the start
  if [ "$strict" ]; then on "$at" && using=$at; fi
  while :; do
    was=$using
    if find_server; then
      miss=0
      if [ "$using" != "$at" ]; then
        if on "$at"; then using=$at; flush; echo "Website filter: names are looked up at $at"; else echo 'Website filter: the lookups could not be sent to the server'; fi
      elif [ $mac ]; then on "$at"           # a network that is new
      elif ! nft list table ip $T >/dev/null 2>&1; then on "$at"; fi     # a firewall that was loaded again took it out
    else
      miss=$((miss+1))
      if [ $miss = 2 ] || { [ $miss = 1 ] && [ -z "$was" ]; }; then
        if [ "$strict" ]; then echo 'Website filter: no answer from the server; nothing opens'
        else off; using=; echo 'Website filter: no answer from the server; this computer uses its own DNS'; fi
      fi
    fi
    sleep "$every" & wait $!
  done
}

# the browsers' own secure dns would go around the filter. files of the school stay as they are
policies() {
  local d f; : >"$made"
  if [ $mac ]; then
    f=$R/Library/Preferences/org.mozilla.firefox
    if defaults read "$f" DNSOverHTTPS__Enabled >/dev/null 2>&1; then return 0; fi
    if ! defaults read "$f" EnterprisePoliciesEnabled >/dev/null 2>&1; then defaults write "$f" EnterprisePoliciesEnabled -bool true; echo 'firefox EnterprisePoliciesEnabled' >>"$made"; fi
    defaults write "$f" DNSOverHTTPS__Enabled -bool false; defaults write "$f" DNSOverHTTPS__Locked -bool true
    printf 'firefox DNSOverHTTPS__Enabled\nfirefox DNSOverHTTPS__Locked\n' >>"$made"
    chmod 644 "$f.plist"
    return 0
  fi
  for d in opt/chrome chromium opt/edge brave; do
    f=$R/etc/$d/policies/managed
    mkdir -p "$f"; echo '{"DnsOverHttpsMode":"off","BuiltInDnsClientEnabled":false}' >"$f/computer-inspector-web.json"
    chmod 644 "$f/computer-inspector-web.json"; echo "file $f/computer-inspector-web.json" >>"$made"
  done
  f=$R/etc/firefox/policies/policies.json
  if [ -e "$f" ]; then echo "Firefox already has policies in $f: add \"DNSOverHTTPS\": {\"Enabled\": false, \"Locked\": true} there by hand."
  else mkdir -p "${f%/*}"; echo '{"policies":{"DNSOverHTTPS":{"Enabled":false,"Locked":true}}}' >"$f"; chmod 644 "$f"; echo "file $f" >>"$made"; fi
}
unpolicies() {
  [ -f "$made" ] || return 0
  local k v d
  while read -r k v; do
    case $k in
      firefox) defaults delete "$R/Library/Preferences/org.mozilla.firefox" "$v" 2>/dev/null;;
      file)
        # a file that somebody has changed since is theirs
        case $(cat "$v" 2>/dev/null) in
          '{"DnsOverHttpsMode":"off","BuiltInDnsClientEnabled":false}'|'{"policies":{"DNSOverHTTPS":{"Enabled":false,"Locked":true}}}')
            rm -f "$v"; d=${v%/*}; while [ "$d" != "$R/etc" ] && [ "$d" != "$R/etc/opt" ] && rmdir "$d" 2>/dev/null; do d=${d%/*}; done;;
        esac;;
    esac
  done <"$made"
  rm -f "$made"
}
stop() {
  if [ $mac ]; then launchctl bootout system "$unit" 2>/dev/null
  else systemctl disable --now computer-inspector-web-filter 2>/dev/null; fi
  return 0
}

case $mode in
  off) off; exit 0;;
  check)
    is_ip "$server" || { echo 'Give the address of the server: --server 192.168.1.20'; exit 1; }
    if ! filter "$server"; then echo "The website filter does not answer at $server."; exit 1; fi
    if ! passes "$server"; then echo "The website filter at $server answers, but looks up no other names."; exit 1; fi
    echo "The website filter answers at $server."; exit 0;;
  watch) is_ip "$server" || exit 2; watch; exit 0;;
esac

[ "$(id -u)" = 0 ] || [ "$R" ] || { echo 'Run this with sudo.'; exit 1; }
if [ $mode = undo ]; then
  stop; off; unpolicies
  rm -f "$unit" "$me" "$dir/web-filter.log"; rmdir "$dir" 2>/dev/null
  [ $mac ] || systemctl daemon-reload
  echo 'The website filter is no longer used on this computer. Restart the browsers.'; exit 0
fi
is_ip "$server" || { echo 'Give the address of the server: --server 192.168.1.20'; exit 1; }
if own "$server"; then echo "$server is this computer. The server's own computer is not filtered. Nothing was changed."; exit 1; fi
if [ ! $mac ]; then
  [ "$R" ] || [ -d /run/systemd/system ] || { echo 'This needs systemd. Nothing was changed.'; exit 1; }
  command -v nft >/dev/null || { echo 'This needs nft: install the package nftables. Nothing was changed.'; exit 1; }
fi
if ! filter "$server" || ! passes "$server"; then
  echo "No answer from the website filter at $server. Turn it on in the dashboard and let port 53 through the server's firewall. Nothing was changed."; exit 1
fi
stop; off; unpolicies
set -e
mkdir -p "$dir" "${unit%/*}"
# only root may change what the service runs
[ "$R" ] || { chown 0:0 "$dir"; chmod 755 "$dir"; }
cp "$0" "$me.new"; chmod 755 "$me.new"; [ "$R" ] || chown 0:0 "$me.new"; mv -f "$me.new" "$me"
if [ $mac ]; then
  cat >"$unit" <<X
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>computer-inspector-web-filter</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>$me</string><string>--watch</string><string>--server</string><string>$server</string>${strict:+<string>--strict</string>}</array>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><true/>
<key>ExitTimeOut</key><integer>20</integer>
<key>StandardOutPath</key><string>$dir/web-filter.log</string>
<key>StandardErrorPath</key><string>$dir/web-filter.log</string>
</dict></plist>
X
else
  cat >"$unit" <<X
[Unit]
Description=Computer Inspector website filter
After=network.target
[Service]
ExecStart=/bin/bash $me --watch --server $server${strict:+ --strict}
ExecStopPost=/bin/bash $me --off
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
X
fi
chmod 644 "$unit"; [ "$R" ] || chown 0:0 "$unit"
policies
if [ $mac ]; then launchctl bootstrap system "$unit"
else systemctl daemon-reload; systemctl enable --now computer-inspector-web-filter; fi
set +e
i=0
while [ $i -lt 15 ]; do
  sleep 1; i=$((i+1))
  if [ $mac ]; then [ -f "$before" ] || [ "$(networksetup -getdnsservers Wi-Fi 2>/dev/null)" = "$server" ]; else nft list table ip $T >/dev/null 2>&1; fi &&
    { echo "Done: names are looked up at $server${strict:+, and nowhere else}. Restart the browsers."; exit 0; }
done
echo "Installed, but the lookups do not go to the server yet: see $([ $mac ] && echo "$dir/web-filter.log" || echo 'journalctl -u computer-inspector-web-filter')"; exit 1
