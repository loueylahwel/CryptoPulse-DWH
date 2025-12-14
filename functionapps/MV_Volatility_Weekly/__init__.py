import pyodbc
import datetime as dt
import logging
import os
import azure.functions as func
from typing import Tuple

SERVER = os.environ.get('SQL_SERVER', 'replace with your infos')
DATABASE = os.environ.get('SQL_DATABASE', 'replace with your infos')
USERNAME = os.environ.get('SQL_USERNAME', 'replace with your infos')
PASSWORD = os.environ.get('SQL_PASSWORD', 'replace with your infos') 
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
        logging.error(f"Failed to connect to DB. Error: {e}")
        return None

def get_previous_week_year(current_dt: dt.datetime) -> Tuple[int, int]:
    """Calculates the year and week_of_year for the week that just completed."""
    last_day_of_previous_week = current_dt - dt.timedelta(days=current_dt.weekday() + 1)
    year, week, _ = last_day_of_previous_week.isocalendar()
    return year, week

def calculate_weekly_mv(conn: pyodbc.Connection, target_year: int, target_week: int):
    """
    Calculates and inserts the weekly volatility metrics for the specified week 
    into MV_Volatility_Weekly. Uses UPSERT logic (DELETE/INSERT) for idempotent runs.
    """
    week_key = (target_year * 100) + target_week
    logging.info(f"Processing weekly MV for week_key: {week_key}")

    query = """
    DELETE FROM MV_Volatility_Weekly
    WHERE week_key = ?;

    WITH WeeklyAggs AS (
        SELECT
            mvd.pair_id,
            (dt.year * 100) + dt.week_of_year AS calculated_week_key,
            AVG(mvd.avg_std_deviation) AS avg_std_deviation,
            MAX(mvd.max_hourly_change) AS max_hourly_change,
            SUM(mvd.daily_snapshot_count) AS weekly_snapshot_count,
            MAX(mvd.daily_range) AS max_daily_range, 
            COUNT(mvd.date_key) AS weekly_day_count
        FROM MV_Volatility_Daily mvd
        JOIN dim_time dt ON mvd.date_key = dt.time_id
        WHERE dt.year = ? AND dt.week_of_year = ?
        GROUP BY mvd.pair_id, (dt.year * 100) + dt.week_of_year
    )
    INSERT INTO MV_Volatility_Weekly (
        week_key, pair_id, avg_std_deviation, max_hourly_change, 
        weekly_open_rate, weekly_close_rate, weekly_range, weekly_day_count
    )
    SELECT
        WA.calculated_week_key AS week_key,
        WA.pair_id,
        WA.avg_std_deviation,
        WA.max_hourly_change,
        (
            SELECT TOP 1 daily_open_rate
            FROM MV_Volatility_Daily mvd_open
            JOIN dim_time dt_open ON mvd_open.date_key = dt_open.time_id
            WHERE mvd_open.pair_id = WA.pair_id 
              AND dt_open.year = ? AND dt_open.week_of_year = ?
            ORDER BY dt_open.date ASC
        ) AS weekly_open_rate,
        (
            SELECT TOP 1 daily_close_rate
            FROM MV_Volatility_Daily mvd_close
            JOIN dim_time dt_close ON mvd_close.date_key = dt_close.time_id
            WHERE mvd_close.pair_id = WA.pair_id 
              AND dt_close.year = ? AND dt_close.week_of_year = ?
            ORDER BY dt_close.date DESC
        ) AS weekly_close_rate,
        WA.max_daily_range AS weekly_range,
        WA.weekly_day_count
    FROM WeeklyAggs WA
    WHERE WA.weekly_day_count > 0;
    """
    
    cursor = None
    try:
        cursor = conn.cursor()
        params = (week_key, target_year, target_week, target_year, target_week, target_year, target_week)
        cursor.execute(query, params) 
        conn.commit()
        logging.info(f"Successfully refreshed MV_Volatility_Weekly for week_key: {week_key}")
        return True
    except pyodbc.Error as e:
        conn.rollback()
        logging.error(f"SQL Error refreshing MV_Volatility_Weekly for {week_key}: {e}")
        return False
    finally:
        if cursor:
            cursor.close()

app = func.FunctionApp()

@app.timer_trigger(schedule="0 30 1 * * 1", arg_name="myTimer", run_on_startup=False) 
def weekly_mv_volatility_trigger(myTimer: func.TimerRequest) -> None:
    """Runs every Monday at 01:30 to calculate weekly volatility metrics."""
    current_time = dt.datetime.now()
    target_year, target_week = get_previous_week_year(current_time)
    
    logging.info(f'Weekly MV Function starting for target week {target_year}-{target_week} at {current_time.strftime("%Y-%m-%d %H:%M:%S")}')
    
    conn = get_db_connection()
    if not conn:
        return
    
    try:
        calculate_weekly_mv(conn, target_year, target_week)
    except Exception as e:
        logging.error(f"Unexpected error in weekly MV function: {e}")
    finally:
        if conn:
            conn.close()