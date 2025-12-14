import pyodbc
import datetime as dt
import logging
import os
import time
from typing import Optional, Dict, Any, Tuple
from binance.client import Client
import azure.functions as func

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

SERVER = os.environ.get('SQL_SERVER', 'replace with your infos')
DATABASE = os.environ.get('SQL_DATABASE', 'replace with your infos')
USERNAME = os.environ.get('SQL_USERNAME', 'replace with your infos')
PASSWORD = os.environ.get('SQL_PASSWORD', 'replace with your infos')
DRIVER = '{ODBC Driver 18 for SQL Server}'

BINANCE_API_KEY = os.environ.get('BINANCE_API_KEY', '')
BINANCE_API_SECRET = os.environ.get('BINANCE_API_SECRET', '')
BINANCE_CLIENT = Client(BINANCE_API_KEY, BINANCE_API_SECRET)

def get_db_connection() -> Optional[pyodbc.Connection]:
    """Establishes a connection to the Azure Data Warehouse with basic retry logic."""
    conn_string = (
        f'DRIVER={DRIVER};'
        f'SERVER={SERVER};'
        f'DATABASE={DATABASE};'
        f'UID={USERNAME};'
        f'PWD={PASSWORD}'
    )
    
    for attempt in range(3):
        try:
            conn = pyodbc.connect(conn_string)
            logging.info(f"Successfully connected to Azure Data Warehouse on attempt {attempt + 1}.")
            return conn
        except pyodbc.Error as e:
            sqlstate = e.args[0]
            if attempt < 2 and ('Login timeout' in str(e) or 'The connection is broken' in str(e)):
                logging.warning(f"Transient connection error ({sqlstate}). Retrying in 2 seconds...")
                time.sleep(2)
            else:
                logging.error(f"FATAL Connection Error ({sqlstate}): Check driver and credentials.")
                return None
    return None

def load_pair_ids_from_db() -> Dict[int, Dict[str, str]]:
    """Fetches the list of active currency pairs from dim_currency_pair at function startup."""
    logging.info("Attempting to load active currency pairs from the database...")
    initial_conn = get_db_connection()
    pairs = {}
    
    if not initial_conn:
        logging.error("Failed to load PAIR_IDS: Database connection failed at startup.")
        return {0: {'symbol': 'BTCUSDT', 'description': 'DEFAULT_FALLBACK'}}
    
    sql = "SELECT pair_id, pair_symbol FROM dim_currency_pair WHERE pair_symbol IS NOT NULL"
    cursor = None
    
    try:
        cursor = initial_conn.cursor()
        cursor.execute(sql)
        for row in cursor.fetchall():
            pair_id, pair_symbol = row
            pairs[pair_id] = {
                'symbol': pair_symbol,
                'description': pair_symbol
            }
        logging.info(f"Successfully loaded {len(pairs)} currency pairs.")
        return pairs
    except pyodbc.Error as e:
        logging.error(f"SQL Error loading PAIR_IDS from dim_currency_pair: {e}")
        return {0: {'symbol': 'BTCUSDT', 'description': 'DEFAULT_FALLBACK_SQL'}}
    finally:
        if cursor:
            cursor.close()
        if initial_conn:
            initial_conn.close()

PAIR_IDS = load_pair_ids_from_db()

def get_time_data(event_dt: dt.datetime) -> Dict[str, Any]:
    """Prepares the time dimension data for insertion."""
    time_id = int(event_dt.strftime('%Y%m%d%H%M%S'))
    return {
        'time_id': time_id,
        'event_time': event_dt.strftime('%Y-%m-%d %H:%M:%S'),
        'date': event_dt.strftime('%Y-%m-%d'),
        'hour': event_dt.hour,
        'minute': event_dt.minute,
        'day_of_week': event_dt.weekday(),
        'day_name': event_dt.strftime('%A'),
        'week_of_year': event_dt.isocalendar()[1],
        'month': event_dt.month,
        'month_name': event_dt.strftime('%B'),
        'year': event_dt.year
    }

def insert_dim_time(conn: pyodbc.Connection, event_dt: dt.datetime) -> int:
    """Inserts a new record into dim_time if it doesn't exist, and returns the time_id."""
    time_data = get_time_data(event_dt)
    time_id = time_data['time_id']
    cursor = None
    
    sql = """
        IF NOT EXISTS (SELECT 1 FROM dim_time WHERE time_id = ?)
        BEGIN
            INSERT INTO dim_time (
                time_id, event_time, date, hour, minute, day_of_week, 
                day_name, week_of_year, month, month_name, year
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        END
    """
    
    try:
        cursor = conn.cursor()
        cursor.execute(sql, (
            time_id,
            time_id, time_data['event_time'], time_data['date'],
            time_data['hour'], time_data['minute'], time_data['day_of_week'],
            time_data['day_name'], time_data['week_of_year'],
            time_data['month'], time_data['month_name'], time_data['year']
        ))
        conn.commit()
    except pyodbc.Error as e:
        logging.warning(f"Error inserting into dim_time (Time ID: {time_id}): {e}")
    finally:
        if cursor:
            cursor.close()
    
    return time_id

def fetch_binance_rate(symbol: str) -> Tuple[float, float]:
    """Fetches the real-time best bid and best ask rate from the Binance Spot API."""
    try:
        book_ticker = BINANCE_CLIENT.get_orderbook_ticker(symbol=symbol)
        bid = float(book_ticker['bidPrice'])
        ask = float(book_ticker['askPrice'])
        return round(bid, 5), round(ask, 5)
    except Exception as e:
        logging.error(f"Error fetching real Bid/Ask for {symbol} from Binance: {e}")
        return 0.0, 0.0

def insert_exchange_rate(conn: pyodbc.Connection, pair_id: int, bid: float, ask: float, event_dt: dt.datetime):
    """Inserts a single exchange rate snapshot into the fact_exchange_rates table."""
    time_id = insert_dim_time(conn, event_dt)
    spread = round(ask - bid, 5)
    event_time_str = event_dt.strftime('%Y-%m-%d %H:%M:%S')
    inserted_at = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    cursor = None
    
    sql = """
        INSERT INTO fact_exchange_rates 
        (event_time, pair_id, time_id, bid_rate, ask_rate, spread, inserted_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """
    
    try:
        cursor = conn.cursor()
        cursor.execute(sql, (event_time_str, pair_id, time_id, bid, ask, spread, inserted_at))
        conn.commit()
    except pyodbc.IntegrityError:
        logging.debug(f"Duplicate entry skipped for Pair {pair_id} at {event_time_str}.")
    except pyodbc.Error as e:
        logging.error(f"SQL Error inserting rate for Pair {pair_id}: {e}")
    except Exception as e:
        logging.error(f"General error inserting rate: {e}")
    finally:
        if cursor:
            cursor.close()

def calculate_and_insert_volatility(conn: pyodbc.Connection, hour_dt: dt.datetime):
    """
    Calculates OHLCV metrics for the given hour and inserts into fact_volatility.
    Relies on the Primary Key constraint (hour_timestamp, pair_id) to prevent duplicates.
    """
    hour_timestamp_str = hour_dt.strftime('%Y-%m-%d %H:00:00')
    inserted_at = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    query = """
        DECLARE @StartHour DATETIME = ?;
        DECLARE @EndHour DATETIME = DATEADD(hour, 1, @StartHour);
        
        WITH HourlyRates AS (
            SELECT 
                pair_id,
                event_time,
                CAST((bid_rate + ask_rate) / 2 AS DECIMAL(10, 5)) AS mid_rate,
                spread,
                ROW_NUMBER() OVER (PARTITION BY pair_id ORDER BY event_time ASC) as rn_asc,
                ROW_NUMBER() OVER (PARTITION BY pair_id ORDER BY event_time DESC) as rn_desc
            FROM fact_exchange_rates
            WHERE event_time >= @StartHour AND event_time < @EndHour
        ),
        Aggregates AS (
            SELECT 
                pair_id,
                MIN(mid_rate) AS low_rate,
                MAX(mid_rate) AS high_rate,
                AVG(mid_rate) AS avg_rate,
                STDEV(mid_rate) AS std_deviation,
                AVG(spread) AS avg_spread,
                COUNT(mid_rate) AS snapshot_count
            FROM HourlyRates
            GROUP BY pair_id
        ),
        OpenClose AS (
            SELECT 
                pair_id,
                MAX(CASE WHEN rn_asc = 1 THEN mid_rate END) AS open_rate,
                MAX(CASE WHEN rn_desc = 1 THEN mid_rate END) AS close_rate
            FROM HourlyRates
            GROUP BY pair_id
        )
        INSERT INTO fact_volatility (
            hour_timestamp, pair_id, open_rate, high_rate, low_rate, close_rate,
            rate_range, rate_range_percent, hourly_change, hourly_change_percent,
            avg_rate, std_deviation, snapshot_count, avg_spread, inserted_at
        )
        SELECT 
            @StartHour AS hour_timestamp,
            A.pair_id,
            OC.open_rate,
            A.high_rate,
            A.low_rate,
            OC.close_rate,
            A.high_rate - A.low_rate AS rate_range,
            (A.high_rate - A.low_rate) / NULLIF(OC.open_rate, 0) * 100 AS rate_range_percent,
            OC.close_rate - OC.open_rate AS hourly_change,
            (OC.close_rate - OC.open_rate) / NULLIF(OC.open_rate, 0) * 100 AS hourly_change_percent,
            A.avg_rate,
            A.std_deviation,
            A.snapshot_count,
            A.avg_spread,
            ? AS inserted_at
        FROM Aggregates A
        JOIN OpenClose OC ON A.pair_id = OC.pair_id
        WHERE A.snapshot_count > 0;
    """
    
    cursor = None
    try:
        cursor = conn.cursor()
        cursor.execute(query, (hour_timestamp_str, inserted_at))
        conn.commit()
        logging.info(f"Successfully calculated and inserted volatility for hour: {hour_timestamp_str}")
        return True
    except pyodbc.IntegrityError:
        logging.info(f"Volatility metrics for {hour_timestamp_str} already exist. Skipping.")
        return True
    except pyodbc.Error as e:
        logging.error(f"Error calculating/inserting volatility for {hour_timestamp_str}: {e}")
        return False
    finally:
        if cursor:
            cursor.close()

@app.timer_trigger(schedule="*/5 * * * * *", arg_name="myTimer", run_on_startup=False, use_monitor=True)
def timer_trigger(myTimer: func.TimerRequest) -> None:
    """
    Main entry point for the Azure Timer Function.
    1. Ingests real-time exchange rates every 5 seconds.
    2. Runs hourly volatility calculation for the previous hour at the top of each hour.
    """
    current_time = dt.datetime.now()
    
    if myTimer.past_due:
        logging.warning('The timer is past due! Some executions may have been skipped.')
    
    logging.info(f'Function executed at {current_time.strftime("%Y-%m-%d %H:%M:%S")}')
    
    conn = get_db_connection()
    if not conn:
        return
    
    try:
        # Ingest real-time exchange rates for all currency pairs
        for pair_id, pair_info in PAIR_IDS.items():
            symbol = pair_info['symbol']
            
            if not symbol:
                logging.warning(f"Skipping pair_id {pair_id} due to missing symbol.")
                continue
            
            bid, ask = fetch_binance_rate(symbol)
            
            if bid > 0 and ask > 0:
                insert_exchange_rate(conn, pair_id, bid, ask, current_time)
        
        logging.debug("Real-time ingestion phase complete.")
        
        # Calculate hourly volatility at the start of each hour
        if current_time.minute < 5:
            previous_hour_dt = current_time.replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
            logging.info(f"Hourly rollover detection. Attempting to calculate volatility for {previous_hour_dt.strftime('%Y-%m-%d %H:00:00')}")
            calculate_and_insert_volatility(conn, previous_hour_dt)
            
    except Exception as e:
        logging.error(f"An unexpected error occurred during function execution: {e}")
    finally:
        if conn:
            conn.close()
            logging.debug("Database connection closed.")