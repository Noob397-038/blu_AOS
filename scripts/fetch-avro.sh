#!/bin/sh
# Take Avro Phonetic's engine from Ubuntu's ibus-avro package into bluaos/data/avro, unchanged.
#
#     scripts/fetch-avro.sh [VERSION]      (default: the version below)
#
# Blu AOS types Bangla by sound with ibus-avro's own JavaScript (Sarim Khan and OmicronLab, MPL-2.0):
# the phonetic rules, the dictionary, autocorrect and the suggestion builder. Only those files are taken;
# IBus, gjs and the preferences window are not. bluaos/avro.py runs them in Qt's JavaScript engine. The
# sums are written beside them, and a test checks the files still match, so what runs is what Ubuntu ships.
# Needs apt-get and dpkg-deb, no admin rights: the package is downloaded, never installed.

set -eu

VERSION=${1:-1.2+git20230914-3}
FILES="autocorrect.js avrodict.js avrolib.js avroregexlib.js dbsearch.js levenshtein.js suffixdict.js suggestionbuilder.js utf8.js"
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT=$HERE/bluaos/data/avro
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

cd "$WORK"
apt-get download "ibus-avro=$VERSION" >/dev/null
dpkg-deb -x ibus-avro_*.deb root
mkdir -p "$OUT"
for file in $FILES; do
    cp "root/usr/share/ibus-avro/$file" "$OUT/$file"
done
cp /usr/share/common-licenses/MPL-2.0 "$OUT/LICENSE"
cp root/usr/share/doc/ibus-avro/copyright "$OUT/COPYRIGHT"
(cd "$OUT" && sha256sum $FILES > SHA256SUMS)
echo "$VERSION" > "$OUT/VERSION"
echo "ibus-avro $VERSION: $(echo $FILES | wc -w) files in $OUT"
