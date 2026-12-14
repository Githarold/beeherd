#!/bin/sh
# BeeHerd.app in a disk image, for macOS (run on a Mac: sips, iconutil, hdiutil):
#   deploy/macos/make-dmg.sh dist/beeherd-macos-arm64 0.11.0 dist   ->  dist/BeeHerd-macos-arm64.dmg
# The app is the release binary as Contents/MacOS/BeeHerd. Opened from Finder it runs `beeherd app` (starts BeeHerd in the
# background, opens the browser signed in) and stays in the menu bar (Open BeeHerd, Quit); no Dock icon. Not signed or
# notarized: the first open needs System Settings > Privacy & Security > Open Anyway (README).
set -eu
cd "$(dirname "$0")/../.."
bin=$1; v=$2; out=$3
arch=${bin##*-}
w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
app="$w/dmg/BeeHerd.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$w/beeherd.iconset"
cp "$bin" "$app/Contents/MacOS/BeeHerd"
chmod 755 "$app/Contents/MacOS/BeeHerd"
for s in 16 32 128 256 512; do
  sips -z $s $s icons/icon-512.png --out "$w/beeherd.iconset/icon_${s}x${s}.png" >/dev/null
  [ $s -le 256 ] && sips -z $((s * 2)) $((s * 2)) icons/icon-512.png --out "$w/beeherd.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$w/beeherd.iconset" -o "$app/Contents/Resources/beeherd.icns"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>BeeHerd</string>
  <key>CFBundleDisplayName</key><string>BeeHerd</string>
  <key>CFBundleIdentifier</key><string>io.github.githarold.beeherd</string>
  <key>CFBundleExecutable</key><string>BeeHerd</string>
  <key>CFBundleIconFile</key><string>beeherd</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$v</string>
  <key>CFBundleVersion</key><string>$v</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
ln -s /Applications "$w/dmg/Applications"
mkdir -p "$out"
hdiutil create -quiet -volname BeeHerd -srcfolder "$w/dmg" -ov -format UDZO "$out/BeeHerd-macos-$arch.dmg"
echo "built $out/BeeHerd-macos-$arch.dmg"
