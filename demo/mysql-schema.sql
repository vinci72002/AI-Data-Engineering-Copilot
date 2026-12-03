USE copilot_test;
CREATE TABLE users (
    user_id BIGINT PRIMARY KEY,
    created_at DATETIME(6) NOT NULL COMMENT 'UTC'
);
CREATE TABLE transactions (
    transaction_id VARCHAR(64) PRIMARY KEY,
    user_id BIGINT NOT NULL,
    kind ENUM('SALE', 'REFUND') NOT NULL,
    amount DECIMAL(18,2) NOT NULL,
    occurred_at DATETIME(6) NOT NULL COMMENT 'UTC',
    ingested_at DATETIME(6) NOT NULL COMMENT 'UTC',
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    INDEX ix_transactions_ingested (ingested_at, transaction_id)
);
CREATE TABLE user_daily_trade (
    user_id BIGINT NOT NULL,
    business_date DATE NOT NULL,
    sale_count BIGINT NOT NULL,
    gross_amount DECIMAL(18,2) NOT NULL,
    refund_amount DECIMAL(18,2) NOT NULL,
    PRIMARY KEY (user_id, business_date)
);
CREATE TABLE incremental_state (
    task_name VARCHAR(80) PRIMARY KEY,
    watermark_at DATETIME(6) NOT NULL,
    watermark_id VARCHAR(64) NOT NULL
);
CREATE TABLE task_run_log (
    run_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    task_name VARCHAR(80) NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    status VARCHAR(20) NOT NULL,
    error_message TEXT
);
