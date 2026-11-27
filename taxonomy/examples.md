# Illustrative Examples of GitHub Abuse Behaviors

This page presents **one concrete, real-world example** for each of the **8 abuse behaviors** in our taxonomy (Section III of the paper). Every example comes from our labeled benchmark (`data/benchmark.jsonl`) and illustrates the observable platform phenomenon in plain language so readers unfamiliar with GitHub internals can quickly understand what each behavior looks like.

> **Note:** These examples document observable platform symptoms only. They do not assert the intent of any individual account.

## Quick Navigation

| Category | Behavior | Example Repository | Benchmark ID |
|---|---|---|---|
| **Discovery Manipulation** | [1. Fake Stars (FS)](#1-fake-stars-fs) | `pCateye/polymarket-kalshi-arbitrage-bot` | `BFS002` |
| | [2. Automatic Updates (AU)](#2-automatic-updates-au) | `oVErCO1okeD-vitEjS/trading-bot-contract-script` | `BAU005` |
| | [3. Keyword Stuffing (KS)](#3-keyword-stuffing-ks) | `sinaptik-ai/panda-agi` | `BKS004` |
| | [4. Typo Squatting (TS)](#4-typo-squatting-ts) | `groupthinking/12-factor-agents` | `BTS003` |
| **Collaboration Abuse** | [5. Issue Spam (IS)](#5-issue-spam-is) | `davidtrushkov/travel` | `BIS006` |
| | [6. Reputation Farming (RF)](#6-reputation-farming-rf) | `android/snippets` | `BRF004` |
| **Credential Forgery** | [7. Spoofed Contributor (SC)](#7-spoofed-contributor-sc) | `mg24242/fx-alert-tool` | `BSC027` |
| | [8. Fake Stats (FK)](#8-fake-stats-fk) | `Tobiasiturre/Tobiasiturre` | `BFK001` |

---

## Discovery Manipulation

### 1. Fake Stars (FS)

**What it is:** On GitHub, users click **Star** to bookmark or endorse a project, and star counts are widely used to judge popularity. In *Fake Stars*, a repository receives a sudden burst of stars from throwaway or low-activity accounts rather than regular developers.

**Example:** `pCateye/polymarket-kalshi-arbitrage-bot` (`BFS002`)

![Fake Stars example: pCateye/polymarket-kalshi-arbitrage-bot](figures/fs.png)

**Observed phenomenon:**
- The repository accumulated **118 stars** in `2025-06` and **176 stars** in `2025-07`, then abruptly dropped to **3 stars** in `2025-08` and **1 star** in `2025-09`.
- Among **15** sampled stargazers from the peak month (`2025-07`), **7** were active on GitHub for only **1 day** (1–2 public events in total), and another **4** were active for only **2–3 days** (3–6 events).

---

### 2. Automatic Updates (AU)

**What it is:** GitHub records every time code is pushed to a repository and surfaces recently updated repositories in search results. In *Automatic Updates*, a repository pushes high-frequency, automated commits that change no real code (for example, repeatedly inserting timestamps or blank comments).

**Example:** `oVErCO1okeD-vitEjS/trading-bot-contract-script` (`BAU005`)

![Automatic Updates example: oVErCO1okeD-vitEjS/trading-bot-contract-script](figures/au.png)

**Observed phenomenon:**
- Between `2026-04-30 00:00` and `2026-05-01 00:00` UTC, the repository recorded **383 pushes** in 24 hours — roughly **1 push every 3.8 minutes**.
- Sampled commits (such as `34973ef7` and `ac04c3e6`) each added exactly **1 line** (`+1 / -0`) to the `LICENSE` file: an HTML timestamp comment (`<!-- Updated: 2026-04-30 20:22:40 -->`), with no substantive code changes.

---

### 3. Keyword Stuffing (KS)

**What it is:** GitHub lets repository owners attach **Topics** (searchable tags) to describe what a project does. In *Keyword Stuffing*, a repository adds trending, unrelated topic tags that have nothing to do with the project's actual code or documentation.

**Example:** `sinaptik-ai/panda-agi` (`BKS004`)

![Keyword Stuffing example: sinaptik-ai/panda-agi](figures/ks.png)

**Observed phenomenon:**
- The repository is a Python library for building AI agents; 8 of its topics (`agent`, `agentic-ai`, `agentic-workflow`, `agents`, `agi`, `data-analysis`, `data-visualization`, `llm`) match its README and description.
- It also attaches **4 trending third-party product names** as topics — `cursor`, `lovable`, `manus`, and `windsurf` — none of which appear anywhere in the repository's description or README.

---

### 4. Typo Squatting (TS)

**What it is:** When developers copy a GitHub project legitimately, they use GitHub's **Fork** feature, which explicitly links back to the original repository. In *Typo Squatting*, a newly created standalone repository (`is_fork = False`) adopts the same or a look-alike name as a popular repository and duplicates its README without being a fork.

**Example:** `groupthinking/12-factor-agents` (`BTS003`)

![Typo Squatting example: groupthinking/12-factor-agents](figures/ts.png)

**Observed phenomenon:**
- `groupthinking/12-factor-agents` was created on `2025-05-13` — **44 days after** the popular repository `humanlayer/12-factor-agents` (`2025-03-30`, **19,317 stars**, **1,426 forks**).
- It uses the exact same repository name, is **not** a GitHub fork (`is_fork = False`, **1 star**, **0 forks**), and copies the original project's README almost verbatim (**97.4%** text similarity, including the original author's greeting `"Hi, I'm Dex..."`).

---

## Collaboration Abuse

### 5. Issue Spam (IS)

**What it is:** A repository's **Issues** tab is meant for bug reports and feature discussions. In *Issue Spam*, external accounts flood a repository's issue tracker with off-topic promotional posts, advertisements, or scam messages completely unrelated to the software.

**Example:** `davidtrushkov/travel` (`BIS006`)

![Issue Spam example: davidtrushkov/travel](figures/is.png)

**Observed phenomenon:**
- `davidtrushkov/travel` is a small Laravel web project (15 stars).
- Unrelated external accounts (`airlines-help1`, `designerrajpkumar429-arch`, `airlinescustomerservice51`, `jonsanstephan05-lang`) opened hundreds of off-topic issues (e.g., `#238`, `#404`, `#510`, `#663`) advertising toll-free airline and travel customer-service phone numbers.

---

### 6. Reputation Farming (RF)

**What it is:** On GitHub, developers review and approve **Pull Requests (PRs)** before code is merged into a project, and these reviews appear in a user's public contribution activity. In *Reputation Farming*, unrelated accounts submit empty or meaningless approvals on PRs that were already merged months or years earlier.

**Example:** `android/snippets` (`BRF004`)

![Reputation Farming example: android/snippets](figures/rf.png)

**Observed phenomenon:**
- Four unrelated external accounts (`Charlesdev27`, `Sammiesorrow198`, `Jose1654`, `Skl5gtrdd4`) submitted **5 empty `APPROVED` reviews** (no review comment or code feedback) on four historical pull requests (`#24`, `#73`, `#93`, `#321`).
- Every approval was posted between **389 and 747 days (over 1–2 years) after** the corresponding PR had already been merged.

---

## Credential Forgery

### 7. Spoofed Contributor (SC)

**What it is:** Git stores an author name and email inside every commit, and GitHub automatically links that email to the matching GitHub account — **unless** the commit is cryptographically signed, Git does not verify who actually wrote it. In *Spoofed Contributor*, a repository owner pushes an unsigned commit whose Git author metadata is set to a famous developer who has never participated in the repository.

**Example:** `mg24242/fx-alert-tool` (`BSC027`)

![Spoofed Contributor example: mg24242/fx-alert-tool](figures/sc.png)

**Observed phenomenon:**
- On `2026-04-30`, repository owner `mg24242` created a new non-fork repository (`0 stars`, `0 forks`) and pushed an **unsigned** commit (`6276fcea50`).
- The commit's Git author metadata attributes it to `mojombo` (a well-known developer with **25,151 followers**), who has **no public activity** in the repository (zero pushes, PRs, or issues) and no matching upstream commit.

---

### 8. Fake Stats (FK)

**What it is:** Many developers customize their GitHub profile page (`<username>/<username>` README) with third-party stat cards (such as `github-readme-stats`) that display their stars, commits, and top languages. In *Fake Stats*, a profile README embeds a stat card configured with **another, unrelated developer's username**, displaying that other account's higher statistics on the owner's profile.

**Example:** `Tobiasiturre/Tobiasiturre` (`BFK001`)

![Fake Stats example: Tobiasiturre/Tobiasiturre](figures/fk.png)

**Observed phenomenon:**
- Account `Tobiasiturre` has **0 followers**, **2 owned repositories**, and **0 total stars**.
- Its profile README embeds `github-readme-stats` cards (both the summary stats card and top-languages card) configured with `?username=bhaveshlohana` — an unrelated account with **49 followers**, **63 repositories**, and **205 stars**, with different display names and no cross-reference between the two profiles.
