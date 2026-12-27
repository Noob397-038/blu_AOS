#!/bin/sh
# Take the Lucide icons Blu AOS draws with into bluaos/data/lucide, unchanged.
#
#     scripts/fetch-lucide.sh [VERSION]      (default: the version below)
#
# Lucide (https://lucide.dev, ISC licence) is the icon set of the new design. Only the icons named in
# bluaos/data/lucide/NAMES are taken, from Lucide's own package (lucide-static, as Lucide publishes it), and
# the package is checked against the sum the registry gives for it before anything is taken from it. The
# licence comes with them, and the sums are written beside them: a test checks the files still match, so what
# is drawn is what Lucide made. bluaos/icons.py reads them.

set -eu

VERSION=${1:-1.52.0}
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT=$HERE/bluaos/data/lucide
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

cd "$WORK"
curl -fsSL -o meta.json "https://registry.npmjs.org/lucide-static/$VERSION"
want=$(python3 -c 'import json; print(json.load(open("meta.json"))["dist"]["shasum"])')
curl -fsSL -o package.tgz "https://registry.npmjs.org/lucide-static/-/lucide-static-$VERSION.tgz"
[ "$(sha1sum package.tgz | cut -d' ' -f1)" = "$want" ] || { echo "fetch-lucide.sh: the package does not match its sum" >&2; exit 1; }
tar -xzf package.tgz
names=$(grep -v '^#' "$OUT/NAMES")
for name in $names; do
    cp "package/icons/$name.svg" "$OUT/$name.svg"
done
cp package/LICENSE "$OUT/LICENSE"
(cd "$OUT" && sha256sum $(for name in $names; do printf '%s.svg ' "$name"; done) > SHA256SUMS)
echo "$VERSION" > "$OUT/VERSION"
echo "lucide-static $VERSION: $(echo $names | wc -w) icons in $OUT"
