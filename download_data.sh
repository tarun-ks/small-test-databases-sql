#!/bin/sh
# Download the public inputs into data/ and check their SHA-256 hashes.
# Every URL is pinned to a fixed commit, so the files do not change.
set -eu
cd "$(dirname "$0")"
mkdir -p data/preds data/bird

SPIDER=https://raw.githubusercontent.com/taoyds/spider/b7b5b8c890cd30e35427348bb9eb8c6d1350ca7c/evaluation_examples
DAIL=https://raw.githubusercontent.com/BeachWang/DAIL-SQL/2061f68112222083134a0c9e2877961ff315ff44/results
DIN=https://raw.githubusercontent.com/MohammadrezaPourreza/Few-shot-NL2SQL-with-prompting/0474801616130413b024fd008b016a190684649e/GPT4_results
BIRDPRED=https://raw.githubusercontent.com/AlibabaResearch/DAMO-ConvAI/faf754671f5b850e1b4d1ff870db37a6a2480df6/bird/llm/exp_result
BIRDDEV=https://huggingface.co/datasets/567-labs/bird-dev-tables/resolve/eea31cef92d753057707d06343929791860b9f10
BIRD25=https://huggingface.co/datasets/birdsql/bird_sql_dev_20251106/resolve/3c11fb193e5439b338e23677fa0aae11e8b85db9/data

get() { echo "  $2"; curl -fsSL --retry 3 -o "$2" "$1"; }

echo "Spider (Yu et al. 2018)"
get "$SPIDER/dev.sql"                         data/dev.sql
get "$SPIDER/examples/tables.json"            data/tables.json
get "$SPIDER/examples/train_spider.json"      data/train_spider.json
get "$SPIDER/gold_example.txt"                data/gold_example.txt

echo "Published Spider predictions"
get "$DAIL/DAIL-SQL%2BGPT-4.txt"              data/preds/dail_gpt4.txt
get "$DAIL/graphix_result.txt"                data/preds/graphix.txt
get "$DIN/DIN-SQL.csv"                        data/preds/din_sql.csv
get "$DIN/GPT4_few_shot.csv"                  data/preds/gpt4_few.csv
get "$DIN/GPT4_zero_shot.csv"                 data/preds/gpt4_zero.csv

echo "BIRD dev (Li et al. 2023) and published predictions"
get "$BIRDDEV/dev.json"                       data/bird/dev.json
get "$BIRDDEV/dev_tables.json"                data/bird/dev_tables.json
get "$BIRD25/dev_20251106-00000-of-00001.json" data/bird/dev_20251106.json
get "$BIRDPRED/turbo_output/predict_dev.json"    data/bird/predict_chatgpt.json
get "$BIRDPRED/turbo_output_kg/predict_dev.json" data/bird/predict_chatgpt_kg.json

echo "Checking hashes"
if command -v sha256sum >/dev/null 2>&1; then sha256sum -c checksums.sha256; else shasum -a 256 -c checksums.sha256; fi
