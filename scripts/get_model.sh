#!/bin/sh
# Download model v2 from the GitHub release into data/models.
set -e
url=https://github.com/hamtaz/transit_predictor/releases/download/v0.1-model
cd "$(dirname "$0")/.."
mkdir -p data/models
if command -v sha256sum >/dev/null; then sha256=sha256sum; else sha256="shasum -a 256"; fi
while read -r expected file; do
    part="data/models/$file.part"
    curl -fL --retry 3 -o "$part" "$url/$file"
    actual=$($sha256 "$part" | cut -d ' ' -f 1)
    if [ "$actual" != "$expected" ]; then
        rm -f "$part"
        echo "wrong checksum for $file, deleted the download" >&2
        exit 1
    fi
    mv "$part" "data/models/$file"
done < scripts/model.sha256
