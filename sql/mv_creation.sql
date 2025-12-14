-- MV_Volatility_Daily: Aggregates fact_volatility (hourly) to daily level.

CREATE TABLE MV_Volatility_Daily (
    date_key BIGINT NOT NULL, -- Corresponds to dim_time.time_id for the start of the day
    pair_id SMALLINT NOT NULL,
    avg_std_deviation REAL,
    max_hourly_change DECIMAL(18, 8),
    daily_open_rate DECIMAL(18, 8),
    daily_close_rate DECIMAL(18, 8),
    daily_range DECIMAL(18, 8),
    daily_snapshot_count INT,
    inserted_at DATETIME DEFAULT GETDATE(),
    PRIMARY KEY (date_key, pair_id),
    -- Foreign Key to dim_currency_pair
    FOREIGN KEY (pair_id) REFERENCES dim_currency_pair(pair_id)
);

-- MV_Volatility_Weekly: Aggregates MV_Volatility_Daily to weekly level.

CREATE TABLE MV_Volatility_Weekly (
    week_key INT NOT NULL, -- Calculated as (year * 100) + week_of_year
    pair_id SMALLINT NOT NULL,
    avg_std_deviation REAL,
    max_hourly_change DECIMAL(18, 8),
    weekly_open_rate DECIMAL(18, 8),
    weekly_close_rate DECIMAL(18, 8),
    weekly_range DECIMAL(18, 8),
    weekly_day_count SMALLINT, -- Count of days traded in the week
    inserted_at DATETIME DEFAULT GETDATE(),
    PRIMARY KEY (week_key, pair_id),
    -- Foreign Key to dim_currency_pair
    FOREIGN KEY (pair_id) REFERENCES dim_currency_pair(pair_id)
);

-- MV_Volatility_Monthly: Aggregates MV_Volatility_Daily to monthly level.

CREATE TABLE MV_Volatility_Monthly (
    month_key INT NOT NULL, -- Calculated as (year * 100) + month
    pair_id SMALLINT NOT NULL,
    avg_std_deviation REAL,
    max_hourly_change DECIMAL(18, 8),
    monthly_open_rate DECIMAL(18, 8),
    monthly_close_rate DECIMAL(18, 8),
    monthly_range DECIMAL(18, 8),
    monthly_day_count SMALLINT,
    inserted_at DATETIME DEFAULT GETDATE(),
    PRIMARY KEY (month_key, pair_id),
    -- Foreign Key to dim_currency_pair
    FOREIGN KEY (pair_id) REFERENCES dim_currency_pair(pair_id)
);