-- Insert the most common currencies (Base and Quote Assets)
INSERT INTO dim_currency (currency_id, currency_code, currency_name, currency_symbol, country) VALUES
(1, 'BTC', 'Bitcoin', '₿', 'Global'),
(2, 'ETH', 'Ethereum', 'Ξ', 'Global'),
(3, 'BNB', 'Binance Coin', 'BNB', 'Global'),
(4, 'USDT', 'Tether', '$', 'Global'),
(5, 'USDC', 'USD Coin', '$', 'Global'),
(6, 'DAI', 'Dai', 'DAI', 'Global'),
(7, 'SOL', 'Solana', 'SOL', 'Global'),
(8, 'XRP', 'Ripple', 'XRP', 'Global'),
(9, 'LTC', 'Litecoin', 'Ł', 'Global'),
(10, 'ADA', 'Cardano', '₳', 'Global');

-- Insert a representative set of active Binance trading pairs
INSERT INTO dim_currency_pair (pair_id, base_currency_id, quote_currency_id, pair_symbol) VALUES
(1, 1, 4, 'BTCUSDT'), -- Bitcoin / Tether
(2, 2, 4, 'ETHUSDT'), -- Ethereum / Tether
(3, 3, 4, 'BNBUSDT'), -- Binance Coin / Tether
(4, 7, 4, 'SOLUSDT'), -- Solana / Tether
(5, 8, 4, 'XRPUSDT'), -- Ripple / Tether
(6, 1, 5, 'BTCUSDC'), -- Bitcoin / USDC
(7, 2, 1, 'ETHBTC'),  -- Ethereum / Bitcoin
(8, 3, 1, 'BNBBTC'),  -- Binance Coin / Bitcoin
(9, 9, 4, 'LTCUSDT'), -- Litecoin / Tether
(10, 10, 4, 'ADAUSDT'); -- Cardano / Tether

