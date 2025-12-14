import pyodbc
import datetime as dt
import logging
import os
import azure.functions as func
from typing import Tuple, Optional 

# --- Configuration & Shared Logic ---
# These variables should match your Function App's environment settings.
SERVER = os.environ.get('SQL_SERVER', 'replace with your infos')
DATABASE = os.environ.get('SQL_DATABASE', 'replace with your infos')
USERNAME = os.environ.get('SQL_USERNAME', 'replace with your infos')
PASSWORD = os.environ.get('SQL_PASSWORD', 'replace with your infos') 
DRIVER = '{ODBC Driver 18 for SQL Server}'

def get_db_connection() -> Optional[pyodbc.Connection]:
    """Establishes a connection to the Azure Data Warehouse."""
    conn_string = (
        f'DRIVER={DRIVER};'
        f'SERVER={SERVER};'
        f'DATABASE={DATABASE};'
        f'UID={USERNAME};'
        f'PWD={PASSWORD}'
    )
    try:
        conn = pyodbc.connect(conn_string)
        logging.info("Successfully connected to Azure Data Warehouse.")
        return conn
    except pyodbc.Error as e:
        logging.error(f"FATAL Connection Error: {e}")
        return None

# --- Helpers ---

def get_previous_month_year(current_dt: dt.datetime) -> Tuple[int, int]:
    """Calculates the year and month for the month that just completed."""
    # Move back to the last day of the previous month
    first_day_current_month = current_dt.replace(day=1)
    last_day_previous_month = first_day_current_month - dt.timedelta(days=1)
    
    return last_day_previous_month.year, last_day_previous_month.month

# --- MV Calculation Logic: MV_Volatility_Monthly ---

def calculate_monthly_mv(conn: pyodbc.Connection, target_year: int, target_month: int):
    """
    Calculates and inserts the monthly volatility metrics for the specified month 
    by aggregating data from MV_Volatility_Daily. Uses DELETE/INSERT for idempotence.
    """
    
    month_key = (target_year * 100) + target_month
    logging.info(f"Processing monthly MV for month_key: {month_key}")

    query = """
    -- 1. DELETE existing records for the target month
    DELETE FROM MV_Volatility_Monthly
    WHERE month_key = ?;

    -- 2. INSERT the newly calculated monthly aggregates
    WITH MonthlyAggs AS (
        SELECT
            mvd.pair_id,
            (dt.year * 100) + MONTH(dt.date) AS calculated_month_key,
            AVG(mvd.avg_std_deviation) AS avg_std_deviation,
            MAX(mvd.max_hourly_change) AS max_hourly_change,
            SUM(mvd.daily_snapshot_count) AS monthly_snapshot_count,
            MAX(mvd.daily_range) AS max_daily_range,
            COUNT(mvd.date_key) AS monthly_day_count
        FROM MV_Volatility_Daily mvd
        JOIN dim_time dt ON mvd.date_key = dt.time_id
        WHERE dt.year = ? AND MONTH(dt.date) = ?
        GROUP BY mvd.pair_id, (dt.year * 100) + MONTH(dt.date)
    )
    INSERT INTO MV_Volatility_Monthly (
        month_key, pair_id, avg_std_deviation, max_hourly_change, 
        monthly_open_rate, monthly_close_rate, monthly_range, monthly_day_count
    )
    SELECT
        MA.calculated_month_key AS month_key,
        MA.pair_id,
        MA.avg_std_deviation,
        MA.max_hourly_change,
        -- Monthly Open: Open rate of the earliest day in the month (Day 1)
        (
            SELECT TOP 1 daily_open_rate
            FROM MV_Volatility_Daily mvd_open
            JOIN dim_time dt_open ON mvd_open.date_key = dt_open.time_id
            WHERE mvd_open.pair_id = MA.pair_id 
              AND dt_open.year = ? AND MONTH(dt_open.date) = ?
            ORDER BY dt_open.date ASC
        ) AS monthly_open_rate,
        -- Monthly Close: Close rate of the latest day in the month (Last Day)
        (
            SELECT TOP 1 daily_close_rate
            FROM MV_Volatility_Daily mvd_close
            JOIN dim_time dt_close ON mvd_close.date_key = dt_close.time_id
            WHERE mvd_close.pair_id = MA.pair_id 
              AND dt_close.year = ? AND MONTH(dt_close.date) = ?
            ORDER BY dt_close.date DESC
        ) AS monthly_close_rate,
        MA.max_daily_range AS monthly_range,
        MA.monthly_day_count
    FROM MonthlyAggs MA
    WHERE MA.monthly_day_count > 0;
    """
    
    cursor = None
    try:
        cursor = conn.cursor()
        # Parameters for DELETE (1) and INSERT (6)
        params = (month_key, target_year, target_month, target_year, target_month, target_year, target_month)
        cursor.execute(query, params) 
        conn.commit()
        logging.info(f"Successfully refreshed MV_Volatility_Monthly for month_key: {month_key}")
        return True
    except pyodbc.Error as e:
        conn.rollback()
        logging.error(f"SQL Error refreshing MV_Volatility_Monthly for {month_key}: {e}")
        return False
    finally:
        if cursor:
            cursor.close()

# --- Azure Function Entry Point (Monthly Timer Trigger) ---

# Schedule: '0 0 2 1 * *' runs on the 1st day of every month at 02:00 (UTC/CET)
app = func.FunctionApp()
@app.timer_trigger(schedule="0 0 2 1 * *", arg_name="myTimer", run_on_startup=False) 
def monthly_mv_volatility_trigger(myTimer: func.TimerRequest) -> None:
    current_time = dt.datetime.now()
    
    # Calculate the year and month for the month that just completed (last month)
    target_year, target_month = get_previous_month_year(current_time)
    
    logging.info(f'Monthly MV Function starting for target month {target_year}-{target_month} at {current_time.strftime("%Y-%m-%d %H:%M:%S")}')
    
    conn = get_db_connection()
    if not conn:
        return 
    
    try:
        calculate_monthly_mv(conn, target_year, target_month)
    except Exception as e:
        logging.error(f"Unexpected error in monthly MV function: {e}")
    finally:
        if conn:
            conn.close()