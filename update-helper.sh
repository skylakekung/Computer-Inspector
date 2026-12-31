#!/bin/sh
# build the helper and put it in place of the one installed on this linux pc or mac. the pin, the
# computer's id and its key stay as they are, so no join key is needed. it asks for the password of sudo
#
#   ./update-helper.sh                         asks for the server's address, Enter keeps what it shows
#   ./update-helper.sh --server 192.168.1.20   use this address
#   ./update-helper.sh --yes                   ask nothing: the address stays
#
# the first time, install it with setup/helper.sh (README, "Remote terminal"). windows: setup/helper.ps1
set -e
cd "$(dirname "$0")"

SERVER=""; YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --server) [ $# -ge 2 ] || { echo "--server needs an address"; exit 1; }; SERVER=$2; shift ;;
    --yes|-y) YES=1 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1 (see ./update-helper.sh --help)"; exit 1 ;;
  esac
  shift
done
[ "$(id -u)" != 0 ] || { echo "Run this without sudo; it asks for the password when it needs it."; exit 1; }

if [ "$(uname -s)" = Darwin ]; then UNIT=/Library/LaunchDaemons/computer-inspector-helper.plist; J=$(sysctl -n hw.ncpu)
else UNIT=/etc/systemd/system/computer-inspector-helper.service; J=$(nproc 2>/dev/null || echo 2); fi
UNIT=${CI_HELPER_UNIT:-$UNIT}                # another one for tests/update_helper_test.py
[ -r "$UNIT" ] || { echo "The helper is not installed on this computer. Install it with setup/helper.sh first (README, \"Remote terminal\")."; exit 1; }

# the value after an option, in the text of a service file or of a running program
after() { sed 's/<[^>]*>/ /g' | tr -s ' \t' '\n\n' | sed -n "/^$1\$/{n;p;q;}"; }
OLD=$(after --host <"$UNIT"); PIN=$(after --pin <"$UNIT"); ID=$(after --id <"$UNIT")
[ -n "$OLD" ] && [ -n "$PIN" ] && [ -n "$ID" ] || { echo "The settings of the installed helper could not be read from $UNIT."; exit 1; }
echo "Installed helper: computer $ID, server $OLD"

if [ -z "$SERVER" ]; then
  SERVER=$OLD
  if [ "$YES" = 0 ] && [ -t 0 ]; then
    # the agent on this computer may know a newer address
    A=$(ps -axo args= 2>/dev/null | grep -E '^([^ ]*/)?agent .*--host ' | head -n 1 | after --host || true)
    if [ -n "$A" ] && [ "$A" != "$OLD" ] && [ "$A" != 127.0.0.1 ]; then echo "The agent on this computer uses another address: $A"; SERVER=$A; fi
    printf 'Address of the server [%s]: ' "$SERVER"
    read -r r || r=""
    [ -z "$r" ] || SERVER=$r
  fi
fi

if [ ! -f build/CMakeCache.txt ]; then cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DSERVER_GUI=OFF; fi
cmake --build build --target helper -j "$J"
echo "Putting it in place (server $SERVER)."
sudo sh setup/helper.sh --server "$SERVER" --pin "$PIN" --id "$ID" --helper build/helper
