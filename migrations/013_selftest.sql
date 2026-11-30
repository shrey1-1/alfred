-- Commands and selftest-full lines that passed a self-test, so the next run only
-- tests what's new or previously failed (`selftest all` ignores this).
CREATE TABLE IF NOT EXISTS selftest_passed (
    key       TEXT PRIMARY KEY,
    passed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
