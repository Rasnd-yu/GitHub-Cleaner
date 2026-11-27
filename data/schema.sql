-- SPREAD dataset: the state of every repository and account at the reference time of the study (2026-05-01).
CREATE TABLE IF NOT EXISTS events (
    event_id UInt64, event_type LowCardinality(String), created_at DateTime('UTC'), actual_created_at DateTime('UTC'),
    actor_id UInt64, actor_login String, repo_id UInt64, repo_name String, org_id UInt64,
    action LowCardinality(String), number UInt32, ref String, title String, author_association LowCardinality(String),
    push_size UInt32, member_login String,
    raw String  -- GitHub event payload, reduced to the fields used by the detectors
) ENGINE = MergeTree ORDER BY (repo_id, event_type, created_at, event_id);

-- Window activity of the stargazers of the fake-star repositories (at most three representative rows per account,
-- preserving first / last time, distinct times, repositories and organizations up to the low-activity thresholds).
CREATE TABLE IF NOT EXISTS stargazer_activity (
    actor_id UInt64, actor_login String, repo_id UInt64, org_id UInt64, created_at DateTime('UTC')
) ENGINE = MergeTree ORDER BY (actor_id, created_at);

CREATE TABLE IF NOT EXISTS repo_snapshots (
    repo_id UInt64, fetched_at DateTime('UTC'), status LowCardinality(String), full_name String, owner_login String,
    owner_type LowCardinality(String), description String, primary_language LowCardinality(String), topics Array(String),
    is_fork Bool, parent_full_name String, default_branch String, created_at Nullable(DateTime('UTC')),
    stargazers UInt32, forks UInt32
) ENGINE = MergeTree ORDER BY repo_id;

CREATE TABLE IF NOT EXISTS repo_readmes (
    repo_id UInt64, status LowCardinality(String), content String   -- status: ok / none (no README)
) ENGINE = MergeTree ORDER BY repo_id;

CREATE TABLE IF NOT EXISTS repo_core_developers (
    repo_id UInt64, fetched_at DateTime('UTC'), developers Array(String)
) ENGINE = MergeTree ORDER BY repo_id;

CREATE TABLE IF NOT EXISTS repo_names (
    repo_name_lc String, repo_id UInt64, repo_name String, first_seen DateTime('UTC'), last_seen DateTime('UTC')
) ENGINE = MergeTree ORDER BY repo_name_lc;

CREATE TABLE IF NOT EXISTS actor_names (
    actor_login_lc String, actor_id UInt64, actor_login String, first_seen DateTime('UTC'), last_seen DateTime('UTC')
) ENGINE = MergeTree ORDER BY actor_login_lc;

CREATE TABLE IF NOT EXISTS user_snapshots (
    user_id UInt64, fetched_at DateTime('UTC'), status LowCardinality(String), login String, name String,
    followers UInt32, public_repos UInt32, repos_listed UInt8, raw String
) ENGINE = MergeTree ORDER BY user_id;

CREATE TABLE IF NOT EXISTS user_repos (
    user_id UInt64, repo_id UInt64, full_name String, stars UInt32, pushed_at Nullable(DateTime('UTC'))
) ENGINE = MergeTree ORDER BY user_id;

CREATE TABLE IF NOT EXISTS login_lookups (login_lc String, user_id UInt64) ENGINE = MergeTree ORDER BY login_lc;

CREATE TABLE IF NOT EXISTS email_accounts (
    email String, user_id UInt64, login String, method LowCardinality(String)
) ENGINE = MergeTree ORDER BY email;

CREATE TABLE IF NOT EXISTS commit_stats (
    repo_id UInt64, sha String, status LowCardinality(String), additions UInt32, deletions UInt32
) ENGINE = MergeTree ORDER BY (repo_id, sha);

CREATE TABLE IF NOT EXISTS commit_files (
    repo_id UInt64, sha String, status LowCardinality(String), file_count UInt32, paths Array(String),
    changes Array(String), additions Array(UInt32), deletions Array(UInt32), binary Array(UInt8), patches Array(String)
) ENGINE = MergeTree ORDER BY (repo_id, sha);

CREATE TABLE IF NOT EXISTS commit_meta (
    repo_id UInt64, sha String, status LowCardinality(String), authored_at Nullable(DateTime('UTC')),
    committed_at Nullable(DateTime('UTC')), committer_login String, signature_state LowCardinality(String),
    signature_valid UInt8, signed_by_github UInt8, pr_numbers Array(UInt32), pr_authors Array(String)
) ENGINE = MergeTree ORDER BY (repo_id, sha);

CREATE TABLE IF NOT EXISTS commit_search (
    sha String, total UInt32, repo_ids Array(UInt64), repo_names Array(String), repo_forks Array(UInt8)
) ENGINE = MergeTree ORDER BY sha;

CREATE TABLE IF NOT EXISTS repo_commit_checks (repo_lc String, sha String, found UInt8) ENGINE = MergeTree ORDER BY repo_lc;

CREATE TABLE IF NOT EXISTS repo_forks_asof (repo_id UInt64, forks UInt32) ENGINE = MergeTree ORDER BY repo_id;
