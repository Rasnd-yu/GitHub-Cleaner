# Illustrative Examples of the Eight GitHub Abuse Behaviors

This document provides concrete, observable examples for each of the eight abuse behaviors in the taxonomy (Sec. III), pairing documented incidents from the taxonomy corpus (`taxonomy/incidents.csv`) with observed instances from the labeled benchmark (`data/benchmark.jsonl`, reference time 2026-05-01). Each entry describes only the observable platform phenomenon.

---

## 1. Discovery Manipulation

### Fake Stars (FS)
- **Reported incident (`I08`, `R31`)**: The *Stargazers Ghost Network* operated more than 3,000 accounts that repeatedly starred, forked, and watched target repositories.
- **Observed example (`BFS002`, `pCateye/polymarket-kalshi-arbitrage-bot`)**: The repository accumulated roughly 300 stars across June–July 2025; sampled stargazers in the peak window were predominantly single- or two-day accounts with star events on only one or a few repositories.

### Automatic Updates (AU)
- **Reported incident (`I14`, `R51`, `R52`)**: A GitHub Actions workflow committed updates to a timestamp file every minute across 133 repositories, accumulating nearly 60,000 commits on a single repository.
- **Observed example (`BAU005`, `oVErCO1okeD-vitEjS/trading-bot-contract-script`)**: The repository recorded 383 pushes within 24 hours, with each sampled commit only appending an `<!-- Updated: ... -->` timestamp comment to `LICENSE`.

### Keyword Stuffing (KS)
- **Reported incident (`I13`, `R45`, `R46`)**: Over 1,115 repositories were tagged with permutations of popular software and game names combined with unrelated download/search terms in their GitHub `topics` field.
- **Observed example (`BKS004`, `sinaptik-ai/panda-agi`)**: A general agent SDK repository was tagged with unrelated product topics (`cursor`, `lovable`, `manus`, `windsurf`) that had no corresponding integration or mention in its `README` or description.

### Typo Squatting (TS)
- **Reported incident (`I11`, `R53`)**: The *Banana Squad* campaign published 67 repositories whose names duplicated existing benign tools while mimicking their project descriptions.
- **Observed example (`BTS003`, `groupthinking/12-factor-agents`)**: A non-fork repository adopted the exact name of the popular `humanlayer/12-factor-agents` and copied its `README` verbatim (including the original author's introduction) without attribution or fork linkage.

---

## 2. Collaboration Abuse

### Issue Spam (IS)
- **Reported incident (`I23`, `R48`, `R49`)**: Unrelated accounts opened forged "Security Alert" issues across nearly 12,000 repositories containing links to an external OAuth application.
- **Observed example (`BIS006`, `davidtrushkov/travel`)**: Multiple accounts unrelated to the repository repeatedly opened off-topic issues advertising airline and travel customer-service phone numbers.

### Reputation Farming (RF)
- **Reported incident (`I38`, `R26`–`R29`)**: Non-member accounts approved or posted short, content-free comments on issues and pull requests that had been closed or merged for over a year.
- **Observed example (`BRF004`, `android/snippets`)**: Four accounts unrelated to the repository submitted five empty approval reviews on pull requests more than one year after those pull requests had been merged.

---

## 3. Credential Forgery

### Spoofed Contributor (SC)
- **Reported incident (`I51`, `R2`; `I40`, `R6`–`R8`)**: Commits pushed to an unrelated repository set the Git author or `Co-authored-by` metadata to a well-known developer's email address, causing GitHub to list that developer as a contributor despite having no activity in the repository.
- **Observed example (`BSC027`, `mg24242/fx-alert-tool`)**: Implementation commits pushed by the repository owner on the day of creation were attributed to a prominent GitHub developer (`mojombo`) who had no prior or subsequent activity in the repository or its owner's projects.

### Fake Stats (FK)
- **Reported incident (`I42`, `R11`)**: Developer profile `README`s embedded third-party statistics widgets referencing other accounts or displayed fabricated contribution and profile statistics.
- **Observed example (`BFK001`, `Tobiasiturre/Tobiasiturre`)**: The profile `README` embedded `github-readme-stats` and `top-langs` cards pointing to a different, unrelated GitHub account (`bhaveshlohana`, 205 stars) rather than the profile owner.
