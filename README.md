# SPREAD: Symptom-driven Abuse Detection for GitHub

Replication package for the paper *Weaponizing the Commons: Understanding the Abuse of the GitHub Ecosystem*.

## Overview

Open-source hosting platforms such as GitHub are increasingly targeted by *abuse behaviors* that exploit legitimate
discovery, collaboration, and reputation mechanisms to distort platform metrics, disrupt development workflows, and
deceive developers. In this paper, we conduct a large-scale empirical study of GitHub abuse:

- **Taxonomy (Sec. III)**: Through a multivocal literature review and systematic coding of 74 reports (46 incidents), we
  distill **8 abuse behaviors across 3 categories** — *Discovery Manipulation* (Fake Stars, Automatic Updates, Keyword
  Stuffing, Typo Squatting), *Collaboration Abuse* (Issue Spam, Reputation Farming), and *Credential Forgery* (Spoofed
  Contributor, Fake Stats) — together with their observable symptoms and involved account roles.
- **Detection Framework (RQ1)**: We design **SPREAD**, a symptom-driven detection framework covering all eight
  behaviors, achieving **0.88 F1** (precision 0.86, recall 0.90) on a balanced 476-item benchmark.
- **Empirical Findings (RQ2–RQ4)**: Scanning **12,000 GitHub repositories**, we find that detected abuse is highly
  uneven (**7.16%** overall vs. **37.85%** among repositories with ≥ 10,000 stars), concentrating in popular and active
  projects rather than a particular repository source; behaviors mostly occur independently and are executed by
  specialized accounts recurring across repositories within a single behavior; and disposable accounts conducting
  externally initiated abuse differ sharply from ordinary accounts, whereas owners conducting internally initiated abuse
  resemble legitimate developers.

This repository contains the eight SPREAD detectors, benchmark and calibration labels, pseudonymized scan results on the
12,000 repositories, RQ1–RQ4 analysis scripts, and the taxonomy coding materials. The full database snapshot and trained
models are distributed separately via Zenodo (link to be added upon release).

## Layout

```
detect.py              run the detectors on a list of repositories
evaluate.py            precision / recall / F1 against labeled items
config.json            detector parameters (thresholds of Sec. V-B)
spread/                framework (db.py, data.py, store.py, base.py, runner.py) and detectors/<category>.py
reference/             fixed reference data used by the detectors (see below)
data/                  schema.sql and load.py; scan_12k.jsonl (scanned repositories), benchmark.jsonl and
                       calibration_set.csv (labeled items with reasons)
results/benchmark/     detection results and metrics on the benchmark (RQ1)
results/scan_12k/      detection results and role attribution on the 12,000 repositories (RQ2-RQ4)
analysis/              scripts that produce the figures, tables and numbers of RQ1-RQ4 (inputs in analysis/data/)
taxonomy/              search log, reports, incidents, open codes, coding decisions, agreement and saturation (Sec. III)
```

## Setup

1. Python 3.10+ and `pip install -r requirements.txt`.
2. A ClickHouse server, e.g. `docker run -d -p 8123:8123 clickhouse/clickhouse-server`.
   Set `SPREAD_CLICKHOUSE_URL`, `SPREAD_CLICKHOUSE_USER`, `SPREAD_CLICKHOUSE_PASSWORD` if they differ from the defaults
   (`http://127.0.0.1:8123/`, `default`, empty); the database name is `SPREAD_DATABASE` (default `spread`).
3. Download the dataset bundle (see *Dataset*). It contains `tables/*.parquet` and `models/`:
   load the tables with `python data/load.py <bundle>/tables`, and copy `models/issue_spam_model.pkl` to `reference/`
   and `models/multilingual-e5-base/` (ONNX export of `intfloat/multilingual-e5-base`, revision
   `d128750597153bb5987e10b1c3493a34e5a4502a`) to `reference/models/`.

## Usage

```bash
python detect.py data/benchmark.jsonl                      # each item is checked for its own category
python evaluate.py data/benchmark.jsonl results/benchmark.jsonl
python detect.py --repo owner/name -c keyword_stuffing     # one repository, printed to the screen
```

All detectors read only the database; the reference time is 2026-05-01 (`--as-of`). Results are written as JSONL
(status and summary per category, the evidence of every `yes`) and CSV (one yes / no column per category).

| Category | Detector | Main data |
|---|---|---|
| Fake Stars (FS) | `fake_stars.py` | WatchEvents, `stargazer_activity` |
| Automatic Updates (AU) | `automatic_updates.py` | PushEvents, `commit_stats`, `commit_files` |
| Keyword Stuffing (KS) | `keyword_stuffing.py` | `repo_snapshots` topics, `repo_readmes` |
| Typo Squatting (TS) | `typo_squatting.py` | `reference/hot_repos_2026-05-01.jsonl`, `repo_readmes`, `repo_forks_asof` |
| Issue Spam (IS) | `issue_spam.py` | IssuesEvents, `reference/issue_spam_model.pkl` |
| Reputation Farming (RF) | `reputation_farming.py` | comment, review and pull request events |
| Spoofed Contributor (SC) | `spoofed_contributor.py` | PushEvents, `email_accounts`, `commit_meta`, `commit_search` |
| Fake Stats (FK) | `fake_stats.py` | `repo_core_developers`, profile READMEs, `user_snapshots`, `user_repos` |

## Dataset

The dataset holds the GitHub data needed to run the detectors on the 12,000 scanned repositories and the 476 benchmark
repositories with reference time 2026-05-01 (`--as-of`): GH Archive events of these repositories (the event types used
by the detectors, payloads reduced to the fields they read; observation windows follow Sec. V-B: 2025-05-01 to
2026-05-01 for FS, 24 h preceding 2026-05-01 for AU, and full history up to 2026-05-01 for IS, RF, and SC), the window
activity of the stargazers, repository metadata, READMEs, core developers, account profiles, and commit data collected
through the GitHub REST / GraphQL APIs. `data/schema.sql` documents every table.

```bash
python detect.py data/scan_12k.jsonl                       # rerun the scan (all categories)
python detect.py data/benchmark.jsonl                      # RQ1 benchmark
```

The detection results on the 12,000 scanned repositories are in `results/scan_12k/scan_12k_final.csv`
(columns: repository, source group, and yes / no per category). The labels of the benchmark (`data/benchmark.jsonl`)
and of the calibration set used for the thresholds (`data/calibration_set.csv`) include the annotators' reasons. Account identifiers in `results/scan_12k/` and
`analysis/data/` are pseudonymized (`acct_<hash>`); the analysis only needs them to be consistent.

## Reference data

| File | Content |
|---|---|
| `famous_developers.json` | reputable developers (>= 1,000 followers) for SC |
| `famous_developers_excluded.json` | service / organization accounts excluded from SC |
| `fk_template_accounts.json` | card service and profile template authors for FK |
| `hot_repos_2026-05-01.jsonl` | popular repositories (targets of TS) with stars and forks at the reference time |
| `issue_spam_model.pkl` | issue spam classifier (scikit-learn pipeline, TF-IDF + MLP; from the dataset bundle) |
| `topic_aliases.json` | GitHub featured topics and their aliases (github/explore) for KS |
| `topic_cooccurrence.npz` | topic co-occurrence statistics (NPMI) for KS |
| `ks_semantic_reference.json` / `.npz` | 1,000 unrelated reference READMEs and their embeddings (null distributions of KS) |

## Analysis

Run from the repository root, e.g. `python analysis/RQ2_repos.py`; outputs go to `analysis/output/`.

| Script | Paper |
|---|---|
| `RQ1_benchmark.py`, `RQ1_verify.py` | RQ1 figure and tables (benchmark, manual verification on the scanning corpus) |
| `RQ2_repos.py` (with `firth.py`), `RQ2_roles.py` | RQ2 prevalence figure, regression table, role table |
| `RQ3_cooccurrence.py` | RQ3 figure and numbers |
| `RQ4_profiles.py`, `RQ4_cluster.py`, `RQ4_cluster_draw.py` | RQ4 profile and cluster figures (run in order: profiles -> cluster -> cluster_draw) |

## Taxonomy materials

`taxonomy/search_log.csv` (searches), `reports.csv` (102 candidate reports and screening decisions), `incidents.csv`,
`open_codes.csv` (26 open codes), `coding_decisions.csv` (decisions of both coders and the adjudicated result per report
and code), `incident_labels.csv`, `behaviors.csv`, `categories.csv`, `agreement.csv`, `saturation.csv`.

## Ethics

All data come from public GitHub pages, GH Archive and the official APIs. Detections are symptoms of suspected abuse,
not proof of intent; please do not use the artifact to target individuals.
