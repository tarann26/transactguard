CREATE TABLE IF NOT EXISTS accounts (
    account_id   VARCHAR2(20) PRIMARY KEY,
    owner_name   VARCHAR2(100),
    opened_date  DATE
);

CREATE TABLE IF NOT EXISTS merchants (
    merchant_id  VARCHAR2(20) PRIMARY KEY,
    name         VARCHAR2(100),
    category     VARCHAR2(50)
);

CREATE TABLE IF NOT EXISTS transactions (
    txn_id       VARCHAR2(36) PRIMARY KEY,
    account_id   VARCHAR2(20) REFERENCES accounts(account_id),
    amount       NUMBER(15,2),
    merchant_id  VARCHAR2(20) REFERENCES merchants(merchant_id),
    txn_ts       DATE,
    location     VARCHAR2(100),
    batch_id     VARCHAR2(36)
);

CREATE TABLE IF NOT EXISTS anomaly_events (
    event_id     VARCHAR2(36) PRIMARY KEY,
    txn_id       VARCHAR2(36),
    rule_name    VARCHAR2(50),
    score        NUMBER(5,2),
    flagged_ts   DATE,
    overridden   NUMBER(1) DEFAULT 0
);

CREATE TABLE IF NOT EXISTS job_log (
    batch_id     VARCHAR2(36) PRIMARY KEY,
    filename     VARCHAR2(255),
    processed_ts DATE,
    record_count NUMBER(10)
);
