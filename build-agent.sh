#!/bin/sh
# build the agent for this computer. on linux one agent works on every desktop (GNOME, KDE,
# Hyprland, Sway, X11) and picks the right way by itself when it starts; this script sees to it
# that everything needed for that is there
#
#   ./build-agent.sh            install what is missing (it asks first), build, and check the result
#   ./build-agent.sh --check    only say what is missing; nothing is installed or built
#   ./build-agent.sh --yes      do not ask before installing
#   ./build-agent.sh --anyway   build without what is missing; some desktops then do not work
#
# packages: Arch (pacman), Debian and Ubuntu (apt), Fedora (dnf), openSUSE (zypper)
set -e
cd "$(dirname "$0")"

CHECK=0; YES=0; ANYWAY=0
for a in "$@"; do
  case "$a" in
    --check) CHECK=1 ;;
    --yes|-y) YES=1 ;;
    --anyway) ANYWAY=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a (see ./build-agent.sh --help)"; exit 1 ;;
  esac
done
has() { command -v "$1" >/dev/null 2>&1; }

if [ "$(uname -s)" = Darwin ]; then
  has cmake || { echo "CMake is not installed: brew install cmake"; exit 1; }
  [ "$CHECK" = 1 ] && { echo "Everything needed is installed."; exit 0; }
  cmake -S . -B build
  cmake --build build --target agent -j "$(sysctl -n hw.ncpu)"
  echo "Built: $(pwd)/build/agent"
  exit 0
fi
[ "$(uname -s)" = Linux ] || { echo "This script is for Linux and macOS. On Windows: run.bat"; exit 1; }

PM=""
for p in pacman apt-get dnf zypper; do has "$p" && { PM=$p; break; }; done

# ---- what is missing: a line of what it is for, and its package
WHAT=""; PKGS=""
need() {   # what for, then the package for pacman, apt, dnf and zypper
  WHAT="$WHAT  - $1
"
  case "$PM" in pacman) k=$2 ;; apt-get) k=$3 ;; dnf) k=$4 ;; zypper) k=$5 ;; *) k="" ;; esac
  for x in $k; do case " $PKGS " in *" $x "*) ;; *) PKGS="$PKGS $x" ;; esac; done
}
lib() {    # module of pkg-config, what for, package for pacman and apt. dnf and zypper know the module's name
  pkg-config --exists "$1" 2>/dev/null || need "$2 (${1%% *})" "$3" "$4" "pkgconfig(${1%% *})" "pkgconfig(${1%% *})"
}
has c++ || has g++ || has clang++ || need "C++ compiler" gcc g++ gcc-c++ gcc-c++
has make || has ninja || need "make" make make make make
has cmake || need "CMake" cmake cmake cmake cmake
has git || need "git, for the libraries that CMake downloads" git git git git
has pkg-config || need "pkg-config" pkgconf pkg-config pkgconf-pkg-config pkg-config
lib "libavcodec >= 58.134" "full view and control, every desktop" ffmpeg libavcodec-dev
lib libavutil              "full view and control, every desktop" ffmpeg libavutil-dev
lib wayland-client         "Wayland desktops" wayland libwayland-dev
has wayland-scanner || need "Wayland desktops (wayland-scanner)" wayland libwayland-bin "pkgconfig(wayland-scanner)" "pkgconfig(wayland-scanner)"
lib xkbcommon              "keyboard on Wayland desktops" libxkbcommon libxkbcommon-dev
lib libpipewire-0.3        "screen of GNOME and KDE" libpipewire libpipewire-0.3-dev
lib gio-2.0                "GNOME and KDE, the icon for asking the teacher" glib2 libglib2.0-dev
lib gio-unix-2.0           "GNOME and KDE" glib2 libglib2.0-dev
lib pangocairo             "the message on the locked screen" pango libpango1.0-dev
lib x11                    "X11 desktops, and drawing on GNOME" libx11 libx11-dev
lib xext                   "X11 desktops, and drawing on GNOME" libxext libxext-dev
lib xfixes                 "X11 desktops" libxfixes libxfixes-dev
lib xrandr                 "X11 desktops" libxrandr libxrandr-dev
lib xtst                   "mouse and keyboard on X11 desktops" libxtst libxtst-dev

# ---- what the desktops on this computer need while the agent runs
DESKS=""
portal() { [ -f "/usr/share/xdg-desktop-portal/portals/$1.portal" ]; }
if has gnome-shell; then
  DESKS="$DESKS GNOME"
  portal gnome || need "GNOME: the window that allows sharing the screen" xdg-desktop-portal-gnome xdg-desktop-portal-gnome xdg-desktop-portal-gnome xdg-desktop-portal-gnome
fi
if has kwin_wayland; then
  DESKS="$DESKS KDE"
  portal kde || need "KDE: the window that allows sharing the screen" xdg-desktop-portal-kde xdg-desktop-portal-kde xdg-desktop-portal-kde xdg-desktop-portal-kde
fi
WLR=0
has Hyprland && { DESKS="$DESKS Hyprland"; WLR=1; }
has sway && { DESKS="$DESKS Sway"; WLR=1; }
if [ "$WLR" = 1 ]; then has grim || need "Hyprland and Sway: the small pictures" grim grim grim grim; fi
if [ -n "$DESKS" ]; then has Xwayland || need "Wayland desktops: showing the teacher's screen, and drawing on GNOME" xorg-xwayland xwayland xorg-x11-server-Xwayland xwayland; fi
has Xorg && DESKS="$DESKS X11"
PKGS=${PKGS# }

echo "Desktops found here:${DESKS:- none (the agent is built for all of them anyway)}"
if [ -n "$WHAT" ]; then
  echo "Missing:"
  printf '%s' "$WHAT"
  case "$PM" in
    pacman)  CMD="pacman -S --needed $PKGS" ;;
    apt-get) CMD="apt-get install $PKGS" ;;
    dnf)     CMD="dnf install $PKGS" ;;
    zypper)  CMD="zypper install $PKGS" ;;
    *)       CMD="" ;;
  esac
  SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
  [ -z "$CMD" ] || printf '%s\n' "Command: $SUDO $CMD" | sed "s/pkgconfig([^)]*)/'&'/g"
  if [ "$CHECK" = 1 ]; then exit 1; fi
  if [ "$ANYWAY" = 0 ]; then
    [ -n "$CMD" ] || { echo "This system's package manager is not known here. Install the above, then run this again."; exit 1; }
    if [ "$YES" = 0 ]; then
      [ -t 0 ] || { echo "Nothing was installed. Run the command above, or this script with --yes."; exit 1; }
      printf 'Install these now? [Y/n] '
      read -r r || r=n
      case "$r" in ""|y|Y|yes) ;; *) echo "Nothing was installed. To build without them: ./build-agent.sh --anyway"; exit 1 ;; esac
    fi
    case "$PM" in
      pacman)  set -- pacman -S --needed --noconfirm ;;
      apt-get) set -- apt-get install -y ;;
      dnf)     set -- dnf install -y ;;
      zypper)  set -- zypper --non-interactive install ;;
    esac
    # shellcheck disable=SC2086
    $SUDO "$@" $PKGS || { echo "The packages were not installed. The list of packages may be old: update the system, then run this again."; exit 1; }
  fi
else
  echo "Everything needed is installed."
  [ "$CHECK" = 1 ] && exit 0
fi

# ---- build. a build folder that is there keeps its settings; cmake looks for the libraries again
if [ -f build/CMakeCache.txt ]; then cmake -S . -B build
else cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DSERVER_GUI=OFF
fi
# one job for each processor, but not more than about 1 GB of free memory each allows
J=$(nproc 2>/dev/null || echo 2)
M=$(awk '/^MemAvailable:/ {print int($2/1048576)}' /proc/meminfo 2>/dev/null || true)
[ -n "$M" ] && [ "$M" -lt "$J" ] && J=$M
[ "$J" -ge 1 ] || J=1
cmake --build build --target agent -j "$J"

# ---- is everything in it?
BAD=0
part() {   # name, then the parts it needs
  n=$1; shift
  for x in "$@"; do grep -qx "$x" build/agent-parts.txt || { echo "  no   $n"; BAD=1; return 0; }; done
  echo "  yes  $n"
}
echo
echo "This agent works with:"
part "GNOME and KDE on Wayland"                HAVE_WAYLAND_FEED HAVE_PORTAL HAVE_GIO HAVE_X11_FEED
part "Hyprland and Sway"                       HAVE_WAYLAND_FEED
part "X11 desktops"                            HAVE_X11 HAVE_X11_FEED
part "The teacher's message and screen"        HAVE_PANGO
part "The icon for asking the teacher"         HAVE_GIO
if [ "$BAD" = 1 ] && [ "$ANYWAY" = 0 ]; then echo "Something is still missing: see the warnings of CMake above."; exit 1; fi
echo "Built: $(pwd)/build/agent"
case "$DESKS" in *GNOME*) systemctl is-active --quiet gdm 2>/dev/null || systemctl is-active --quiet gdm3 2>/dev/null || echo "Note: GNOME can only be locked when GDM is the sign-in screen." ;; esac
echo "To start it, copy the command from the dashboard: Settings > Add a computer."
