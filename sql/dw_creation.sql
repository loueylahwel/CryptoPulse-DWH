CREATE TABLE dim_currency (
    currency_id      TINYINT PRIMARY KEY,
    currency_code    VARCHAR(5) NOT NULL UNIQUE,
    currency_name    VARCHAR(100),
    currency_symbol  VARCHAR(5),
    country          VARCHAR(50)
);  
CREATE TABLE dim_time (
    time_id          BIGINT PRIMARY KEY,
    event_time       DATETIME NOT NULL UNIQUE,
    date             DATE NOT NULL,
    hour             TINYINT NOT NULL,
    minute           TINYINT NOT NULL,
    day_of_week      TINYINT,
    day_name         VARCHAR(10),
    week_of_year     TINYINT,
    month_name       VARCHAR(10),
    year             SMALLINT
);
CREATE TABLE dim_currency_pair (
    pair_id            SMALLINT PRIMARY KEY,
    base_currency_id   TINYINT NOT NULL,
    quote_currency_id  TINYINT NOT NULL,
    pair_symbol        VARCHAR(10) NOT NULL UNIQUE,
    -- Foreign Key Constraints
    FOREIGN KEY (base_currency_id) REFERENCES dim_currency(currency_id),
    FOREIGN KEY (quote_currency_id) REFERENCES dim_currency(currency_id)
);
CREATE TABLE fact_exchange_rates (
    event_time       DATETIME NOT NULL,
    pair_id          SMALLINT NOT NULL,
    bid_rate         DECIMAL(18, 8),
    ask_rate         DECIMAL(18, 8),
    spread           DECIMAL(18, 8),
    inserted_at      DATETIME NOT NULL,
    -- Composite Primary Key
    PRIMARY KEY (event_time, pair_id),
    -- Foreign Key Constraints
    FOREIGN KEY (pair_id) REFERENCES dim_currency_pair(pair_id),
    -- You may also link event_time to dim_time.event_time for better consistency
    -- FOREIGN KEY (event_time) REFERENCES dim_time(event_time)
);
CREATE TABLE fact_volatility (
    hour_timestamp          DATETIME NOT NULL,
    pair_id                 SMALLINT NOT NULL,
    open_rate               DECIMAL(18, 8),
    high_rate               DECIMAL(18, 8),
    low_rate                DECIMAL(18, 8),
    close_rate              DECIMAL(18, 8),
    rate_range              DECIMAL(18, 8),
    rate_range_percent      REAL,
    hourly_change           DECIMAL(18, 8),
    hourly_change_percent   DECIMAL(18, 8),
    avg_rate                DECIMAL(18, 8),
    std_deviation           REAL,
    snapshot_count          SMALLINT,
    avg_spread              DECIMAL(18, 8),
    inserted_at             DATETIME NOT NULL,
    -- Composite Primary Key
    PRIMARY KEY (hour_timestamp, pair_id),
    -- Foreign Key Constraint
    FOREIGN KEY (pair_id) REFERENCES dim_currency_pair(pair_id)
);