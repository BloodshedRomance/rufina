#!/bin/bash
# Build dist/Rufina-x86_64.AppImage: Rufina with its own Python and Qt.
# Needs curl, tar, file and the xcb helper libraries (see .github/workflows/ci.yml).
set -euo pipefail
cd "$(dirname "$0")/.."
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/rufina/__init__.py)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
app="$work/AppDir"
mkdir -p "$app" dist

py_repo=https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest
auth=()
[ -z "${GITHUB_TOKEN:-}" ] || auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
url="$(curl -fsSL "${auth[@]}" "$py_repo" |
  grep -o 'https://[^"]*cpython-3\.14\.[0-9]*%2B[0-9]*-x86_64-unknown-linux-gnu-install_only_stripped\.tar\.gz' | head -n1)"
[ -n "$url" ] || { echo "no Python build found" >&2; exit 1; }
echo "Python: ${url##*/}"
curl -fsSL "$url" | tar -xz -C "$app"
py="$app/python/bin/python3"
"$py" -m pip install --quiet --disable-pip-version-check --no-compile \
  "PySide6-Essentials>=6.5" "jeepney>=0.8"
site="$("$py" -c 'import site; print(site.getsitepackages()[0])')"
cp -r src/rufina "$site/"

# Drop what Rufina doesn't use. Keep the listed plugins, then only the Qt
# libraries that something still needs.
qt="$site/PySide6"
find "$qt" -mindepth 1 -maxdepth 1 ! -name '__init__.py' ! -name '_*.py' ! -name 'support' \
  ! -name 'Qt' ! -name 'libpyside6.*' ! -name 'Qt*.so' -exec rm -rf {} +
find "$qt" -maxdepth 1 -name 'Qt*.so' ! -name 'QtCore.*' ! -name 'QtGui.*' \
  ! -name 'QtWidgets.*' ! -name 'QtDBus.*' -delete
find "$qt/Qt" -mindepth 1 -maxdepth 1 ! -name lib ! -name plugins -exec rm -rf {} +
find "$qt/Qt/plugins" -mindepth 1 -maxdepth 1 ! -name 'platforms' ! -name 'platformthemes' \
  ! -name 'platforminputcontexts' ! -name 'iconengines' ! -name 'imageformats' \
  ! -name 'wayland-*' ! -name 'xcbglintegrations' ! -name 'styles' -exec rm -rf {} +
find "$qt/Qt/plugins/imageformats" -type f ! -name '*svg*' ! -name '*jpeg*' ! -name '*ico*' -delete
find "$qt/Qt/plugins/platforms" -type f ! -name '*xcb*' ! -name '*wayland*' ! -name '*offscreen*' -delete

# Qt's X11 support needs these, and several distributions don't preinstall them.
ldconfig="$(command -v ldconfig || echo /sbin/ldconfig)"
"$py" -m pip install --quiet --disable-pip-version-check --target "$work/tools" patchelf
for lib in libxcb-{cursor,icccm,image,keysyms,render-util,util,randr,render,shape,shm,sync,xfixes,xkb} \
  libxkbcommon libxkbcommon-x11; do
  found="$("$ldconfig" -p | awk -v lib="$lib.so." 'index($1, lib) == 1 && /x86-64/ && !n++ {print $NF}')"
  [ -n "$found" ] || { echo "$lib not found" >&2; exit 1; }
  cp -L "$found" "$qt/Qt/lib/"
  # They depend on each other, and must not rely on copies in the system.
  "$work/tools/bin/patchelf" --set-rpath '$ORIGIN' "$qt/Qt/lib/$(basename "$found")"
done

while :; do  # removing one library can make another unneeded
  find "$qt" "$site/shiboken6" -name '*.so*' -type f -print0 |
    xargs -0 -n1 objdump -p 2>/dev/null | awk '/NEEDED/{print $2}' | sort -u > "$work/needed"
  removed=0
  for lib in "$qt"/Qt/lib/*; do
    grep -qxF "$(basename "$lib")" "$work/needed" || { rm -rf "$lib"; removed=1; }
  done
  [ "$removed" -eq 1 ] || break
done

"$py" -m pip uninstall --quiet --disable-pip-version-check -y pip
lib="$app/python/lib/python3.14"
rm -rf "$app"/python/{include,share} "$app"/python/lib/{tcl*,tk*,itcl*,thread*,libtcl*,libtk*,pkgconfig} \
  "$lib"/{idlelib,tkinter,turtledemo,ensurepip,test,pydoc_data} "$lib"/lib-dynload/_tkinter*
find "$app/python/bin" -mindepth 1 ! -name 'python3*' -delete
find "$app" -name __pycache__ -prune -exec rm -rf {} +
"$py" -m compileall -q -s "$app" "$lib"

cp src/rufina/rufina.desktop src/rufina/rufina.svg "$app/"
ln -s rufina.svg "$app/.DirIcon"
cat > "$app/AppRun" <<'RUN'
#!/bin/sh
here="$(dirname "$(readlink -f "$0")")"
exec "$here/python/bin/python3" -I -m rufina "$@"
RUN
chmod +x "$app/AppRun"

tool="$work/appimagetool"
curl -fsSLo "$tool" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x "$tool"
ARCH=x86_64 VERSION="$version" "$tool" --appimage-extract-and-run --no-appstream \
  "$app" dist/Rufina-x86_64.AppImage
ls -l dist/Rufina-x86_64.AppImage
