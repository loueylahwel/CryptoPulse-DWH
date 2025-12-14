import pyodbc
import datetime as dt
import logging
import os
import azure.functions as func

# --- Configuration & Shared Logic ---
# Provided Configuration Details:
SERVER = os.environ.get('SQL_SERVER', 'currencyexchangedw.database.windows.net')
DATABASE = os.environ.get('SQL_DATABASE', 'DW')
USERNAME = os.environ.get('SQL_USERNAME', 'bl9')
# WARNING: NEVER hardcode secrets in production code. Use Key Vault/App Settings.
PASSWORD = os.environ.get('SQL_PASSWORD', '94V@p7JhSM') 
DRIVER = '{ODBC Driver 18 for SQL Server}' 

def get_db_connection():
    """Establishes and returns a pyodbc connection to the SQL Database."""
    try:
        conn_string = (f'DRIVER={DRIVER};'
                       f'SERVER={SERVER};'
                       f'DATABASE={DATABASE};'
                       f'UID={USERNAME};'
                       f'PWD={PASSWORD}')
        conn = pyodbc.connect(conn_string)
        logging.info("Successfully connected to the database.")
        return conn
    except Exception as e:
        # Use logging.exception for full stack trace if necessary
        logging.error(f"Failed to connect to DB using connection string. Error: {e}")
        return None

# --- MV Calculation Logic: MV_Volatility_Daily ---

def calculate_daily_mv(conn: pyodbc.Connection, target_date: dt.date):
    """
    Calculates and inserts the daily volatility metrics for the specified target_date 
    into MV_Volatility_Daily. Uses UPSERT logic (DELETE/INSERT) for idempotent runs.
    """
    
    # Calculate the exact start and end timestamps for the target day
    start_time_str = target_date.strftime('%Y-%m-%d 00:00:00')
    end_time_str = (target_date + dt.timedelta(days=1)).strftime('%Y-%m-%d 00:00:00')
    
    logging.info(f"Processing daily MV for data date: {target_date.isoformat()}")

    # **CRITICAL FIXES in SQL:**
    # 1. DailyRates CTE was incorrect for OPEN/CLOSE selection. It should select the whole hour record.
    # 2. Daily Open/Close selection within the final SELECT statement was incorrect.
    #    - **Daily Open:** Should be the `open_rate` from the record with the *minimum* `hour_timestamp`.
    #    - **Daily Close:** Should be the `close_rate` from the record with the *maximum* `hour_timestamp`.
    
    query = """
    -- 1. DELETE existing records for the target date to ensure idempotence
    DELETE FROM MV_Volatility_Daily
    WHERE EXISTS (
        SELECT 1 FROM dim_time dt 
        WHERE dt.time_id = MV_Volatility_Daily.date_key 
          AND dt.date = ? 
    );

    -- 2. INSERT the newly calculated daily aggregates
    WITH DailyExtremes AS (
        -- Find the open/close rates for the first and last hours of the target day
        SELECT
            fv.pair_id,
            CAST(fv.hour_timestamp AS DATE) AS trading_date,
            
            -- Daily Open Rate (Open rate of the very first hour)
            MAX(CASE WHEN fv.hour_timestamp = (SELECT MIN(hour_timestamp) FROM fact_volatility WHERE pair_id = fv.pair_id AND hour_timestamp >= ? AND hour_timestamp < ?) 
                     THEN fv.open_rate ELSE NULL END) AS daily_open_rate,
            
            -- Daily Close Rate (Close rate of the very last hour)
            MAX(CASE WHEN fv.hour_timestamp = (SELECT MAX(hour_timestamp) FROM fact_volatility WHERE pair_id = fv.pair_id AND hour_timestamp >= ? AND hour_timestamp < ?) 
                     THEN fv.close_rate ELSE NULL END) AS daily_close_rate
                     
        FROM fact_volatility fv
        WHERE fv.hour_timestamp >= ? AND fv.hour_timestamp < ?
        GROUP BY fv.pair_id, CAST(fv.hour_timestamp AS DATE)
    ),
    Aggregates AS (
        -- Calculate aggregates (AVG, MAX, SUM, HIGH, LOW)
        SELECT
            fv.pair_id,
            CAST(fv.hour_timestamp AS DATE) AS trading_date,
            AVG(fv.std_deviation) AS avg_std_deviation,
            MAX(fv.hourly_change) AS max_hourly_change,
            SUM(fv.snapshot_count) AS daily_snapshot_count,
            MAX(fv.high_rate) AS daily_high,
            MIN(fv.low_rate) AS daily_low
        FROM fact_volatility fv
        WHERE fv.hour_timestamp >= ? AND fv.hour_timestamp < ?
        GROUP BY fv.pair_id, CAST(fv.hour_timestamp AS DATE)
    )
    INSERT INTO MV_Volatility_Daily (
        date_key, pair_id, avg_std_deviation, max_hourly_change, 
        daily_open_rate, daily_close_rate, daily_range, daily_snapshot_count
    )
    SELECT
        -- Use the time_id of the first hour of the day as the date_key
        (SELECT TOP 1 time_id FROM dim_time WHERE date = A.trading_date ORDER BY event_time ASC) AS date_key,
        A.pair_id,
        A.avg_std_deviation,
        A.max_hourly_change,
        DE.daily_open_rate,
        DE.daily_close_rate,
        A.daily_high - A.daily_low AS daily_range,
        A.daily_snapshot_count
    FROM Aggregates A
    JOIN DailyExtremes DE ON A.pair_id = DE.pair_id AND A.trading_date = DE.trading_date
    WHERE A.daily_snapshot_count > 0;
    """
    
    cursor = None
    try:
        cursor = conn.cursor()
        # Bindings for the query:
        # 1: DELETE date
        # 2/3: DailyExtremes MIN range
        # 4/5: DailyExtremes MAX range
        # 6/7: DailyExtremes main range
        # 8/9: Aggregates range
        params = (
            target_date, 
            start_time_str, end_time_str, 
            start_time_str, end_time_str,
            start_time_str, end_time_str,
            start_time_str, end_time_str
        )
        cursor.execute(query, params) 
        conn.commit()
        logging.info(f"Successfully refreshed MV_Volatility_Daily for data date: {target_date.isoformat()}. Rows affected: {cursor.rowcount}")
        return True
    except pyodbc.Error as e:
        conn.rollback()
        logging.error(f"SQL Error refreshing MV_Volatility_Daily for {target_date.isoformat()}: {e}")
        return False
    finally:
        if cursor:
            cursor.close()

# --- Azure Function Entry Point (Daily Timer Trigger) ---

# Schedule: '0 0 1 * * *' runs every day at 01:00 (UTC/CET)
app = func.FunctionApp()
@app.timer_trigger(schedule="0 0 1 * * *", arg_name="myTimer", run_on_startup=False) 
def daily_mv_volatility_trigger(myTimer: func.TimerRequest) -> None:
    current_time = dt.datetime.now()
    
    # Target the data for the day that just completed (Yesterday)
    target_date = (current_time - dt.timedelta(days=1)).date()
    
    logging.info(f'Daily MV Function starting for target date {target_date.isoformat()} at {current_time.strftime("%Y-%m-%d %H:%M:%S")}')
    
    conn = get_db_connection()
    if not conn:
        return # Abort if DB connection fails
    
    try:
        calculate_daily_mv(conn, target_date)
    except Exception as e:
        logging.error(f"Unexpected error in daily MV function: {e}")
    finally:
        if conn:
            conn.close()
            logging.debug("Database connection closed.")