#!/bin/sh
# Download model v2 from the GitHub release into data/models.
set -e
url=https://github.com/hamtaz/transit_predictor/releases/download/v0.1-model
cd "$(dirname "$0")/.."
mkdir -p data/models
for file in model_v2.txt model_v2_categories.json; do
    curl -fL --retry 3 -o "data/models/$file.part" "$url/$file"
    mv "data/models/$file.part" "data/models/$file"
done
