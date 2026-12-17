#!/bin/sh
# Build a one-file `beeherd` for the machine this runs on, with PyInstaller.
#   deploy/build-binary.sh [OUTDIR]     (default ./dist) -> OUTDIR/beeherd-<os>-<arch>[.exe]
# Needs Python 3.12+ with venv. PyInstaller is installed into a throwaway venv, never into your system.
set -eu
cd "$(dirname "$0")/.."
out=${1:-dist}
PYINSTALLER_VERSION=${PYINSTALLER_VERSION:-6.22.3}   # pinned; bump on purpose

case "$(uname -s)" in
  Linux) os=linux ;; Darwin) os=macos ;; MINGW*|MSYS*|CYGWIN*) os=windows ;;
  *) echo "unsupported OS: $(uname -s)" >&2; exit 1 ;;
esac
case "$(uname -m)" in
  x86_64|amd64) arch=x86_64 ;; arm64|aarch64) arch=arm64 ;;
  *) echo "unsupported CPU: $(uname -m)" >&2; exit 1 ;;
esac
name=beeherd-$os-$arch; sep=:; ext=
[ "$os" = windows ] && { ext=.exe; sep=';'; }

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
python3 -m venv "$work/venv"
if [ "$os" = windows ]; then py="$work/venv/Scripts/python"; else py="$work/venv/bin/python"; fi
"$py" -m pip install --quiet "pyinstaller==$PYINSTALLER_VERSION"

# Git Bash on Windows writes /d/a/... and PyInstaller (a Windows program) misreads it: hand it D:/a/... and stop MSYS rewriting arguments.
# (Set only now: the venv above is made with the usual conversion.)
if [ "$os" = windows ]; then w() { cygpath -m "$1"; }; export MSYS2_ARG_CONV_EXCL='*'; else w() { printf %s "$1"; }; fi
icon=; [ "$os" = windows ] && { "$py" deploy/windows/make-ico.py "$(w "$work/beeherd.ico")"; icon="--icon=$(w "$work/beeherd.ico")"; }
# The view files sit at the bundle root, next to the beeherd/ package, which is where it looks (APP = the folder above it).
# Entry beeherd.py imports the package at the top, so every submodule is in the bundle.
"$py" -m PyInstaller --onefile --clean --noconfirm --name "$name" $icon \
  --distpath "$(w "$work/dist")" --workpath "$(w "$work/build")" --specpath "$(w "$work")" \
  --add-data "$(w "$PWD")/view.html$sep." --add-data "$(w "$PWD")/view.css$sep." --add-data "$(w "$PWD")/view.js$sep." \
  --add-data "$(w "$PWD")/live.js$sep." --add-data "$(w "$PWD")/pwa.js$sep." --add-data "$(w "$PWD")/sw.js$sep." --add-data "$(w "$PWD")/manifest.webmanifest$sep." --add-data "$(w "$PWD")/icons${sep}icons" \
  --add-data "$(w "$PWD")/i18n${sep}i18n" --add-data "$(w "$PWD")/fonts${sep}fonts" \
  beeherd.py

mkdir -p "$out"
mv "$work/dist/$name$ext" "$out/"
echo "built $out/$name$ext"
