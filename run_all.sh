#!/bin/sh
# Rerun every experiment and rebuild every number and chart in the paper.
# Run ./download_data.sh first. Times are from an 18-core laptop.
set -eu
cd "$(dirname "$0")"
PY=${PYTHON:-python3}

$PY -B merge_study.py                   # Spider dev, flat queries         (15 s)
$PY -B merge_study.py --train           # Spider train, flat queries       (1 min)
$PY -B tiny_db_study.py                 # Spider dev: one tiny database and nested queries (15 s)
$PY -B tiny_db_study.py --train         # Spider train: the same (1 min)
$PY -B real_errors.py                   # Spider dev: real errors of five prediction sets (1 min)
$PY -B bird_study.py                    # BIRD dev: all three studies (8 min)
$PY -B bird_study.py --gold2025         # BIRD dev with the revised 2025 gold (12 min)
$PY -B merge_study.py --seed 7771       # Spider dev again with a second seed (15 s)
$PY -B real_errors.py --seed 7771       # Spider real errors with a second seed (1 min)
$PY -B bird_study.py --seed 7771        # BIRD real errors with a second seed (5 min)

$PY -B summarize_mutants.py
for f in all bird bird25; do
  $PY -B summarize_real_errors.py raw_realerr_$f.json
  $PY -B summarize_real_errors.py raw_realerr_$f.json --agg
  $PY -B summarize_real_errors.py raw_realerr_$f.json --nonagg
done
$PY -B paper/numbers.py                 # -> paper/numbers.md
$PY -B paper/figures.py                 # -> paper/figures/*.tex
