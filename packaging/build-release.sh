#!/bin/sh
# Build the release files into dist/. Needs git and python with pip.
set -eu
cd "$(dirname "$0")/.."
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/rufina/__init__.py)"
rm -rf dist build
mkdir dist

# Archiving the tree rather than the commit keeps the file independent of git history.
git archive --mtime="$(git log -1 --format=%cI)" --prefix="rufina-$version/" \
  --format=tar 'HEAD^{tree}' | gzip -n9 > "dist/rufina-$version.tar.gz"

# Build from the archive so that uncommitted files can't slip in.
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar -xzf "dist/rufina-$version.tar.gz" -C "$work"
python3 -m pip wheel --quiet --disable-pip-version-check --no-deps -w dist "$work/rufina-$version"
wheel="rufina-$version-py3-none-any.whl"
{
  sed -e "s/@VERSION@/$version/; s/@WHEEL@/$wheel/" \
      -e "s/@SHA256@/$(sha256sum "dist/$wheel" | cut -d' ' -f1)/" packaging/installer.sh.in
  base64 "dist/$wheel"
} > dist/rufina-installer.sh
chmod +x dist/rufina-installer.sh
ls -l dist
