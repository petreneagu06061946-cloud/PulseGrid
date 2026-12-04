#!/usr/bin/env bash
# Ambaleaza pachetele de livrare: aplicatia + puntele.
set -e
cd "$(dirname "$0")/.."
zip -q -j ../PulseGrid-v35-sandisolar-feyree.zip PulseGrid-v35-sandisolar-feyree.html assets/pulsegrid-house.jpg     docs/Ghid_PulseGrid_v35.md docs/Ghid_Adaptare_PulseGrid_SANDISOLAR_Feyree.md
zip -q -j ../pulsegrid-bridge.zip bridge/*
echo "gata: $(ls -la ../*.zip)"
