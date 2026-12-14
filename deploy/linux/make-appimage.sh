#!/bin/sh
# BeeHerd as an AppImage, for Linux (one file: make it executable and double-click it):
#   deploy/linux/make-appimage.sh dist/beeherd-linux-x86_64 dist   ->  dist/BeeHerd-linux-x86_64.AppImage
# It runs `beeherd app` (starts BeeHerd in the background, opens the browser signed in) and adds BeeHerd to the desktop's
# app list. Updates replace the AppImage file itself. Built with appimagetool (pinned below), downloaded into a temp folder.
set -eu
cd "$(dirname "$0")/../.."
bin=$1; out=$2
arch=${bin##*-}; t=x86_64; [ "$arch" = arm64 ] && t=aarch64
APPIMAGETOOL_VERSION=${APPIMAGETOOL_VERSION:-1.9.1}
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
d="$w/BeeHerd.AppDir"
mkdir -p "$d/usr/bin"
cp "$bin" "$d/usr/bin/beeherd"
chmod 755 "$d/usr/bin/beeherd"
printf '#!/bin/sh\nexec "$APPDIR/usr/bin/beeherd" "$@"\n' > "$d/AppRun"
chmod 755 "$d/AppRun"
printf '[Desktop Entry]\nType=Application\nName=BeeHerd\nComment=The go-between for your personal agents\nExec=beeherd app\nIcon=beeherd\nTerminal=false\nCategories=Network;Office;\n' > "$d/beeherd.desktop"
cp icons/icon-512.png "$d/beeherd.png"
curl -fsSL -o "$w/appimagetool" "https://github.com/AppImage/appimagetool/releases/download/$APPIMAGETOOL_VERSION/appimagetool-$t.AppImage"
chmod 755 "$w/appimagetool"
mkdir -p "$out"
ARCH=$t APPIMAGE_EXTRACT_AND_RUN=1 "$w/appimagetool" --no-appstream "$d" "$out/BeeHerd-linux-$arch.AppImage" >"$w/log" 2>&1 || { cat "$w/log"; exit 1; }
echo "built $out/BeeHerd-linux-$arch.AppImage"
