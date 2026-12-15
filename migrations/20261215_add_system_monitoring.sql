-- Additive schema: operational aggregates only. No patient records modified.
CREATE TABLE IF NOT EXISTS system_metric_minutes (
    bucket TIMESTAMPTZ PRIMARY KEY,
    requests INTEGER NOT NULL DEFAULT 0,
    client_errors INTEGER NOT NULL DEFAULT 0,
    server_errors INTEGER NOT NULL DEFAULT 0,
    latency_total_ms BIGINT NOT NULL DEFAULT 0,
    latency_max_ms BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS system_service_checks (
    service VARCHAR(40) PRIMARY KEY,
    status VARCHAR(30) NOT NULL,
    detail VARCHAR(200) NOT NULL,
    checked_at TIMESTAMPTZ NOT NULL
);
