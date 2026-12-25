# Small Test Databases for SQL: What Merging Hides and What Minimality Misses

Code, raw results and scripts for the paper of the same name (PVLDB, Experiment,
Analysis and Benchmark paper, under submission).

The study asks two questions about small test databases for SQL queries.
First, when several small test databases are merged into one, how often does a
database that caught a bug on its own stop catching it? Second, how many real
text-to-SQL errors do small, targeted databases miss compared with random ones?

Everything reruns on a laptop in about 30 minutes. No database server is needed:
all queries run on SQLite through Python's built-in `sqlite3` module.

## Contents

| File | What it does |
|---|---|
| `mutate.py` | Loads Spider and BIRD queries and schemas, selects queries, and makes single-step mutants (8 operators). |
| `merge_study.py` | Mutant study: smallest witness databases, naive merge, smart placement and random greedy fixtures. |
| `tiny_db_study.py` | One database of at most 5, 8 or 12 rows: random greedy against a cancellation-aware optimiser. Also runs the mutant study on nested queries. |
| `real_errors.py` | Real errors of five published Spider prediction sets, and which fixtures catch them. |
| `bird_study.py` | All three studies on BIRD dev. With `--gold2025` it uses the revised 2025 gold queries. |
| `summarize_mutants.py` | Bootstrap intervals for the mutant and tiny-database studies. |
| `summarize_real_errors.py` | Bootstrap intervals for the real-error studies. |
| `paper/numbers.py` | Writes every number used in the paper to `paper/numbers.md`. |
| `paper/figures.py` | Draws every chart in the paper as a TikZ file in `paper/figures/`. |
| `download_data.sh` | Downloads the benchmarks and published predictions from fixed commits and checks their SHA-256 hashes. |
| `run_all.sh` | Reruns every experiment, summary, number and chart. |
| `results/` | The raw results and summaries used in the paper. |

## Setup

You need Python 3.10 or newer and one package.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
./download_data.sh
```

We used Python 3.15.2, SQLite 3.54.1 and sqlglot 30.41.0 on macOS.
`download_data.sh` fetches about 28 MB into `data/` and stops if any hash differs.

## Rerun everything

```sh
./run_all.sh
```

This overwrites the files in `results/` and `paper/`. All runs use fixed seeds.
A rerun from a clean copy with the versions above gave the same results in every file;
only the recorded run times (`seconds`) differ. The script uses all
CPU cores. On an 18-core laptop the BIRD runs take about 8, 12 and 5 minutes,
and every other step takes about a minute or less.

To run one step, call its script directly, for example `python -B merge_study.py --train`.
The first lines of each script list its options and output files.
`python -B merge_study.py --quick` runs 8 queries as a quick check.

## Where each result in the paper comes from

| In the paper | Result files | Made by |
|---|---|---|
| Table 1 (workloads) | `raw.json`, `raw_train.json`, `raw_nested*.json`, `raw_bird*.json`, `raw_realerr_*.json` | `paper/numbers.py` |
| Figure 3 (witness sizes) | `raw.json`, `raw_train.json`, `raw_bird.json` and nested files | `paper/figures.py` |
| Figures 4, 6, 7 (merging, causes, where hiding occurs) | `raw*.json`, `scaled_summary.json` | `paper/figures.py` |
| Figure 5 (random greedy) | `raw*.json` | `paper/figures.py` |
| Figure 8 (one tiny database) | `raw_s1*.json`, `scaled_summary.json` | `paper/figures.py` |
| Figure 9 and Table 2 (real errors) | `raw_realerr_all.json`, `raw_realerr_bird.json`, `realerr_summary_*.json` | `paper/figures.py`, `paper/numbers.py` |
| BIRD 2025 gold check (Section 7) | files with `bird25` in the name | `paper/numbers.py` |
| Second seed (Section 7) | `raw_seed7771.json`, `raw_realerr_all_seed7771.json`, `raw_realerr_bird_seed7771.json` | `merge_study.py`, `real_errors.py` and `bird_study.py` with `--seed 7771`; `paper/numbers.py` |

All numbers in the text, with their 95% intervals, are in `paper/numbers.md`.

## Names used in the result files

| Key | Meaning |
|---|---|
| `rr_B{1,2,3}_masked` | Naive merge: witnesses dealt in turn into B databases. Number of mutants hidden by the merge. |
| `rr_B*_artifact` | Mutants that only look hidden because of key renaming during the merge. They are not counted as hidden. |
| `opt_B*_masked` | Smart placement: 60 steps of local search over which database each witness goes to. |
| `opt_B*_artifact` | The same key-renaming misses for smart placement, counted with the same rule. |
| `rand_B*_masked_mean` | Mean over 20 random placements of the witnesses, with the same rule. |
| `rand_N*_B*_killed` | Unselected random: the first B databases of the same pool, chosen without looking at mutants. |
| `m2_N{10,25,50}_B*_killed` | Random greedy: the B best of 2,000 random databases with at most N rows. Number of mutants caught. |
| `m2_N*`, `cao_N*`, `rand_N*` in `raw_s1*.json` | One database of at most N rows: random greedy (`m2`), the cancellation-aware optimiser (`cao`) and the unselected first database of the pool (`rand`). |
| `fixtures` in `raw_realerr_*.json` | For each fixture, the wrong predictions it catches. `random25_unselected_B*` takes the first B pool databases. `random25_plus_matched_B2` adds to the best random database the random database, out of 2,000 with at most as many rows as the one-database naive merge (`naive_B1_rows`), that catches the most remaining mutants; its realized size is `matched_rows`. `random25_plus_exact_B2` does the same with random databases that have exactly as many rows in each table as the merged database (`exact_rows`). The mixed fixture in the paper is `naive_B1` together with `random25_B1`. |
| `per_mut` | One record per mutant: operator, witness size, and the outcome of each fixture. |
| `grouped_or_nonscalar`, `nonadditive_interaction`, `additive_cancellation` | The three causes of hiding: multi-value output (the answer is not a single number), non-additive interaction, and additive cancellation. |
| `n_killable`, `n_witnessed` | Mutants that some generated database separates, and those with a witness of at most 6 rows per table. |
| `s1_*` in `scaled_summary.json` | Summaries of the one-tiny-database study. |
| `status` in `raw_realerr_*.json` | `wrong`, `error` (fails to run) or `possibly_correct` (no generated database separates it from gold). |

## Data and licences

The code is released under the MIT licence (see `LICENSE`).

The data are not stored in this repository. `download_data.sh` fetches them from
their sources, and they keep their own licences:

- Spider (Yu et al., EMNLP 2018): github.com/taoyds/spider.
- BIRD dev (Li et al., NeurIPS 2023) and its 2025 revision: huggingface.co/datasets/birdsql/bird_sql_dev_20251106.
  The original dev split is fetched from the mirror huggingface.co/datasets/567-labs/bird-dev-tables.
- DAIL-SQL with GPT-4 and Graphix-T5 predictions: github.com/BeachWang/DAIL-SQL.
- DIN-SQL, GPT-4 few-shot and GPT-4 zero-shot predictions: github.com/MohammadrezaPourreza/Few-shot-NL2SQL-with-prompting.
- BIRD ChatGPT predictions: github.com/AlibabaResearch/DAMO-ConvAI.

The files in `results/` contain gold queries and predictions copied from these
sources. Those parts remain under the licences of their sources.
