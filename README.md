# Weaponizing the Commons: Understanding the Abuse of the GitHub Ecosystem

Official replication package and detection framework (**SPREAD**) for the paper *Weaponizing the Commons: Understanding
the Abuse of the GitHub Ecosystem*.

## Paper Summary

Open-source hosting platforms such as GitHub have become critical infrastructure of the modern software supply chain.
Beyond traditional code-level vulnerabilities, these platforms face covert socio-technical *abuse behaviors* that
exploit legitimate discovery, collaboration, and reputation mechanisms to distort platform metrics, disrupt development
workflows, and deceive developers.

Through a multivocal literature review and systematic coding of **74 abuse reports**, we distill a
taxonomy of **8 representative abuse behaviors across 3 categories** — *Discovery Manipulation* (Fake Stars, Automatic
Updates, Keyword Stuffing, Typo Squatting), *Collaboration Abuse* (Issue Spam, Reputation Farming), and *Credential
Forgery* (Spoofed Contributor, Fake Stats) — and implement **SPREAD**, a symptom-driven detection framework deployed
across **12,000 GitHub repositories**. Concrete illustrated examples of all eight behaviors are available in
**[taxonomy/examples.md](taxonomy/examples.md)**.

### Research Questions & Key Findings

- **RQ1 — Detection Effectiveness** (*How accurate and effective is SPREAD?*)
  Evaluated on a balanced benchmark of **478** labeled instances covering all eight behaviors, SPREAD achieves an
  overall **F1 of 0.88** (precision **0.86**, recall **0.90**). Manual verification on the scanning corpus—covering
  **344** behavior instances (precision **0.92**, NPV **0.99**) and **60** whole repositories (**0.92** exact match,
  **0.99** per-behavior agreement)—further validates its performance beyond the benchmark.
- **RQ2 — Prevalence & Involved Accounts** (*How prevalent are abuse behaviors across repositories, and which accounts are involved?*)
  Across **12,000** repositories (trending, companion, and general), abuse is detected in **7.16%** overall and rises to
  **37.85%** among repositories with ≥ 10,000 stars; the higher prevalence in trending repositories (**14.42%** vs.
  **2.00%** in general) is largely explained by popularity and activity. Externally initiated *Issue Spam* and
  *Reputation Farming* target popular projects, whereas *Typo Squatting* concentrates in small, young copycats. Among
  **22,231** involved accounts, core developers of externally targeted projects are victims rather than perpetrators,
  and automated accounts mainly act as media for *Issue Spam*.
- **RQ3 — Co-occurrence Patterns** (*Do abuse behaviors exhibit co-occurrence patterns?*)
  Only **7.68%** of flagged repositories exhibit more than one behavior, mostly trending repositories. The dominant pair
  (*Issue Spam* and *Reputation Farming*) is largely explained by target popularity and is carried out by different
  accounts. Multi-behavior accounts are predominantly victims or beneficiaries (only one account perpetrates two
  behaviors); abuse accounts instead specialize and recur across repositories within a single behavior.
- **RQ4 — Account Characteristics** (*What are the characteristics of accounts involved in abuse behaviors?*)
  Profiling **21,152** accounts across four roles against non-abuse reference accounts reveals a clear divergence:
  accounts executing externally initiated abuse (fake stargazers, spammers, reputation farmers) are young, inactive, and
  often deleted, forming a distinct low-profile cluster; in contrast, owners conducting internally initiated abuse
  (e.g., *Keyword Stuffing*) closely resemble ordinary developers, showing that detection must rely on behavioral
  evidence rather than static profile metadata.

The full ClickHouse database snapshot, trained models, and archived replication bundle are hosted on Zenodo:
[https://doi.org/10.5281/zenodo.24589827](https://doi.org/10.5281/zenodo.24589827).

## Repository Structure

```
detect.py              run the detectors on a list of repositories
evaluate.py            precision / recall / F1 against labeled items
config.json            detector parameters (thresholds calibrated in Sec. V-A)
spread/                framework (db.py, data.py, store.py, base.py, runner.py) and detectors/<category>.py
reference/             fixed reference data used by the detectors (see below)
data/                  schema.sql and load.py; scan_12k.jsonl (scanned repositories), benchmark.jsonl and
                       calibration_set.csv (labeled items with reasons)
results/benchmark/     detection results and metrics on the benchmark (RQ1)
results/scan_12k/      detection results, role attribution, and RABBIT bot classification of stargazers on the 12,000 repositories (RQ2-RQ4)
analysis/              scripts that produce the figures, tables and numbers of RQ1-RQ4 (inputs in analysis/data/)
taxonomy/              report collection and three-step coding materials: open coding, card sorting, adjudication, and cumulative coverage (Sec. III)
```

## Setup

1. Python 3.10+ and `pip install -r requirements.txt`.
2. A ClickHouse server, e.g. `docker run -d -p 8123:8123 clickhouse/clickhouse-server`.
   Set `SPREAD_CLICKHOUSE_URL`, `SPREAD_CLICKHOUSE_USER`, `SPREAD_CLICKHOUSE_PASSWORD` if they differ from the defaults
   (`http://127.0.0.1:8123/`, `default`, empty); the database name is `SPREAD_DATABASE` (default `spread`).
3. Download the dataset bundle from Zenodo ([https://doi.org/10.5281/zenodo.24589827](https://doi.org/10.5281/zenodo.24589827)),
   which provides the 24 `*.parquet` table files and `models.tar.gz`:
   place the `.parquet` files in a `tables/` directory and load them with `python data/load.py tables/`, and extract
   `models.tar.gz` so that `issue_spam_model.pkl` is placed in `reference/` and `multilingual-e5-base/` (ONNX export of
   `intfloat/multilingual-e5-base`, revision `d128750597153bb5987e10b1c3493a34e5a4502a`) is placed in `reference/models/`.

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

The dataset holds the GitHub data needed to run the detectors on the 12,000 scanned repositories and the 478 benchmark
repositories with reference time 2026-05-01 (`--as-of`): GH Archive events of these repositories (the event types used
by the detectors, payloads reduced to the fields they read; observation windows follow Sec. IV and the Supplementary Material: 2025-05-01 to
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
| `RQ1_benchmark.py`, `RQ1_verify.py`, `RQ1_verify_repo.py` | RQ1 figure, tables, and numbers (benchmark, manual verification on the scanning corpus, repository-level verification) |
| `RQ2_repos.py` (with `firth.py`), `RQ2_roles.py` | RQ2 prevalence figure, regression table, role table |
| `RQ3_cooccurrence.py` | RQ3 figure and numbers |
| `RQ4_profiles.py`, `RQ4_cluster.py`, `RQ4_cluster_draw.py` | RQ4 profile and cluster figures (run in order: profiles -> cluster -> cluster_draw) |

## Taxonomy materials

[taxonomy/examples.md](taxonomy/examples.md) presents illustrated real-world examples for all eight behaviors.
Report collection and screening are documented in `search_log.csv` (56 search queries) and `reports.csv`
(102 candidate reports: 74 in coding scope, 7 set aside, and 21 excluded or replaced). Across the 74 included
reports, we extract 219 verbatim behavioral descriptions (`description_id`, linked to their source via `report_id`)
and execute a three-step qualitative coding process (eight CSV tables in UTF-8 without BOM):

1. **Independent open coding (`1_*`).** `1_descriptions.csv` lists all 219 extracted source descriptions.
   `1_open_coding.csv` records `coder1_open_label` and `coder2_open_label` side by side, where two coders
   independently assign short descriptive labels to each unit (290 distinct open labels in total) prior to codebook
   construction.
2. **Card sorting (`2_*`).** `2_card_sorting.csv` consolidates the open labels into 26 cards (`L01–L26`):
   19 behavior cards grouped into 8 abuse behaviors across 3 categories, and 7 set-aside cards.
   `2_behaviors.csv` summarizes the number of supporting descriptions and source reports for each behavior.
3. **Independent relabeling and adjudication (`3_*`).** Applying the resulting codebook independently to all
   219 descriptions, the two coders achieve exact behavior-set agreement on 197 descriptions (89.95%,
   Cohen's κ = 0.87) before adjudication. An adjudicator then resolves all 22 disagreements through discussion;
   `3_adjudication.three.csv` records each description's open labels, independent relabeling decisions
   (`coder1_relabel`, `coder2_relabel`), final behavior and card assignments, and adjudication rationale.
   `3_saturation.three.csv` tracks cumulative card and behavior coverage across the 74 reports ordered by
   publication date (all 8 behaviors are covered within the first 25 reports).

### Example Source Reports

Representative reports from `taxonomy/reports.csv` illustrating each abuse behavior (see `taxonomy/reports.csv` and
`taxonomy/3_adjudication.three.csv` for all 74 coded reports):

| Behavior | Example reports |
|---|---|
| **Fake Stars (FS)** | [R31: Stargazers Ghost Network (Check Point Research)](https://research.checkpoint.com/2024/stargazers-ghost-network/); [R38: Six Million (Suspected) Fake Stars in GitHub (He et al., ICSE 2026)](https://arxiv.org/abs/2412.13459); [R10: The GitHub Black Market (Wired)](https://www.wired.com/story/github-stars-black-market-coders-cheat/) |
| **Automatic Updates (AU)** | [R20: GitHub Search Manipulation via Automated Commits (Checkmarx)](https://checkmarx.com/blog/new-technique-to-trick-developers-detected-in-an-open-source-supply-chain-attack/); [R51: The strange tale of ischhfd83 (Sophos)](https://www.sophos.com/en-us/blog/the-strange-tale-of-ischhfd83-when-cybercriminals-eat-their-own); [R43: GitVenom Malicious Repositories (Kaspersky)](https://www.kaspersky.com/blog/malicious-code-in-github/53085/) |
| **Keyword Stuffing (KS)** | [R45: Thousands of "Mods" and "Cracks" Scam Investigation (timsh.org)](https://timsh.org/github-scam-investigation-thousands-of-mods-and-cracks-stealing-your-data/); [R20: Malicious Repos with Popular Topics (Checkmarx)](https://checkmarx.com/blog/new-technique-to-trick-developers-detected-in-an-open-source-supply-chain-attack/); [R46: Topic Poisoning in Fake "Mods" and "Cracks" (GBHackers)](https://gbhackers.com/new-github-scam/) |
| **Typo Squatting (TS)** | [R53: Banana Squad Exploits GitHub Repos (ReversingLabs)](https://www.reversinglabs.com/blog/threat-actor-banana-squad-exploits-github-repos-in-new-campaign); [R14: Over 100,000 Infected Repos / Repo Confusion (Apiiro)](https://apiiro.com/blog/malicious-code-campaign-github-repo-confusion-attack/); [R60: Fake OpenClaw Installers on GitHub (Huntress)](https://www.huntress.com/blog/openclaw-github-ghostsocks-infostealer) |
| **Issue Spam (IS)** | [R48: Fake "Security Alert" Issues on ~12,000 Repos (BleepingComputer)](https://www.bleepingcomputer.com/news/security/fake-security-alert-issues-on-github-use-oauth-app-to-hijack-accounts/); [R36: 'GitHub Scanner' Campaign Abusing Issues (BleepingComputer)](https://www.bleepingcomputer.com/news/security/clever-github-scanner-campaign-abusing-repos-to-push-malware/); [R34: Malware Disguised as Fixes in GitHub Comments (Bitdefender)](https://www.bitdefender.com/blog/hotforsecurity/beware-of-malware-disguised-as-fixes-in-github-comments/) |
| **Reputation Farming (RF)** | [R28: OpenSSF Warns of Reputation Farming on Closed Issues/PRs (Socket)](https://socket.dev/blog/openssf-warns-of-reputation-farming-using-closed-github-issues-and-prs); [R26: OpenSSF Siren Advisory on Closed Issues/PRs (oss-security)](https://seclists.org/oss-sec/2024/q2/304); [R59: AI Agent Targeting Maintainers for Reputation Farming (InfoWorld)](https://www.infoworld.com/article/4132851/open-source-maintainers-are-being-targeted-by-ai-agent-as-part-of-reputation-farming.html) |
| **Spoofed Contributor (SC)** | [R6: Unverified Commits & Author Spoofing (Checkmarx)](https://checkmarx.com/blog/unverified-commits-are-you-unknowingly-trusting-attackers-code/); [R42: Systematic Analysis of GitHub Contribution Attribution (Holtgrave et al., NDSS 2025)](https://www.ndss-symposium.org/wp-content/uploads/2025-613-paper.pdf); [R57: GitHub Commit Autopsy (ramimac.me)](https://ramimac.me/commit-autopsy/) |
| **Fake Stats (FK)** | [R11: 5 Ways Attackers Fool Victims with Fake GitHub Profiles (Checkmarx Zero)](https://zero.checkmarx.com/5-easy-ways-attackers-fool-victims-with-fake-github-profiles); [R5: Understanding Promotion-as-a-Service on GitHub (Du et al., ACSAC 2020)](https://doi.org/10.1145/3427228.3427258); [R56: Developers Are Gaming Their GitHub Profiles (HackerNoon)](https://hackernoon.com/developers-are-gaming-their-github-profiles) |

## Ethics

All data come from public GitHub pages, GH Archive and the official APIs. Detections are symptoms of suspected abuse,
not proof of intent; please do not use the artifact to target individuals.
