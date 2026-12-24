-- ---------------------------------------------------------------------------
-- Margin Trading Brokerage Management System
-- 05_seed.sql  --  realistic starting book
--
-- Strategy: only clients, ledgers (cash) and stocks are inserted directly.
-- All positions and blocked margin are built by replaying orders and trades
-- through the actual triggers -- so the seeded book is guaranteed to be
-- internally consistent, because the system itself produced it.
-- ---------------------------------------------------------------------------

USE margin_trading_db;

-- ---------------------------------------------------------------------------
-- Clients (user -> trading_account -> demat_account -> ledger_account)
-- ---------------------------------------------------------------------------

-- Phone and PAN numbers are deliberately not valid ones.
INSERT INTO user (user_id, name, email, phone, pan_no) VALUES
    (1, 'Aarav Sharma', 'aarav.sharma@example.com', '0000000001', 'ZZZZZ0001Z'),
    (2, 'Priya Nair', 'priya.nair@example.com', '0000000002', 'ZZZZZ0002Z'),
    (3, 'Rohan Mehta', 'rohan.mehta@example.com', '0000000003', 'ZZZZZ0003Z'),
    (4, 'Sneha Kulkarni', 'sneha.kulkarni@example.com', '0000000004', 'ZZZZZ0004Z'),
    (5, 'Vikram Rao', 'vikram.rao@example.com', '0000000005', 'ZZZZZ0005Z'),
    (6, 'Ananya Iyer', 'ananya.iyer@example.com', '0000000006', 'ZZZZZ0006Z'),
    (7, 'Kabir Malhotra', 'kabir.malhotra@example.com', '0000000007', 'ZZZZZ0007Z'),
    (8, 'Divya Pillai', 'divya.pillai@example.com', '0000000008', 'ZZZZZ0008Z'),
    (9, 'Arjun Bose', 'arjun.bose@example.com', '0000000009', 'ZZZZZ0009Z'),
    (10, 'Meera Krishnan', 'meera.krishnan@example.com', '0000000010', 'ZZZZZ0010Z');

INSERT INTO trading_account (account_id, user_id, status, risk_level) VALUES
    (101, 1,  'ACTIVE', 'MEDIUM'),
    (102, 2,  'ACTIVE', 'LOW'),
    (103, 3,  'ACTIVE', 'HIGH'),
    (104, 4,  'ACTIVE', 'MEDIUM'),
    (105, 5,  'ACTIVE', 'LOW'),
    (106, 6,  'ACTIVE', 'MEDIUM'),
    (107, 7,  'ACTIVE', 'LOW'),
    (108, 8,  'ACTIVE', 'HIGH'),
    (109, 9,  'ACTIVE', 'MEDIUM'),
    (110, 10, 'ACTIVE', 'HIGH');

INSERT INTO demat_account (demat_id, user_id, dp_id, bo_id) VALUES
    (201, 1,  'IN300001', 'BO000101'),
    (202, 2,  'IN300002', 'BO000102'),
    (203, 3,  'IN300003', 'BO000103'),
    (204, 4,  'IN300004', 'BO000104'),
    (205, 5,  'IN300005', 'BO000105'),
    (206, 6,  'IN300006', 'BO000106'),
    (207, 7,  'IN300007', 'BO000107'),
    (208, 8,  'IN300008', 'BO000108'),
    (209, 9,  'IN300009', 'BO000109'),
    (210, 10, 'IN300010', 'BO000110');

-- Opening capital only; margin_used stays 0 until trades settle through
-- the triggers below.
INSERT INTO ledger_account (ledger_id, account_id, cash_bal) VALUES
    (301, 101, 750000.00),
    (302, 102, 500000.00),
    (303, 103, 1200000.00),
    (304, 104, 400000.00),
    (305, 105, 650000.00),
    (306, 106, 900000.00),
    (307, 107, 350000.00),
    (308, 108, 800000.00),
    (309, 109, 550000.00),
    (310, 110, 300000.00);

INSERT INTO cash_transaction
    (account_id, txn_type, amount, balance_after, note, created_at) VALUES
    (101, 'DEPOSIT', 750000.00, 750000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (102, 'DEPOSIT', 500000.00, 500000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (103, 'DEPOSIT', 1200000.00, 1200000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (104, 'DEPOSIT', 400000.00, 400000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (105, 'DEPOSIT', 650000.00, 650000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (106, 'DEPOSIT', 900000.00, 900000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (107, 'DEPOSIT', 350000.00, 350000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (108, 'DEPOSIT', 800000.00, 800000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (109, 'DEPOSIT', 550000.00, 550000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY),
    (110, 'DEPOSIT', 300000.00, 300000.00, 'Account opening deposit', NOW() - INTERVAL 10 DAY);

-- ---------------------------------------------------------------------------
-- Market watchlist (NSE equities, prices in INR)
-- ---------------------------------------------------------------------------

INSERT INTO stock (stock_id, symbol, company_name, sector, current_price, prev_close) VALUES
    (1,  'RELIANCE',   'Reliance Industries',      'Energy',            2856.70, 2841.15),
    (2,  'TCS',        'Tata Consultancy Services','IT Services',       4123.45, 4150.20),
    (3,  'INFY',       'Infosys',                  'IT Services',       1867.30, 1859.75),
    (4,  'HDFCBANK',   'HDFC Bank',                'Banking',           1642.85, 1637.40),
    (5,  'ICICIBANK',  'ICICI Bank',               'Banking',           1189.40, 1194.85),
    (6,  'SBIN',       'State Bank of India',      'Banking',            812.25,  808.90),
    (7,  'TATAMOTORS', 'Tata Motors',              'Automobile',        1043.60, 1051.25),
    (8,  'ITC',        'ITC Limited',              'FMCG',               465.80,  463.55),
    (9,  'WIPRO',      'Wipro',                    'IT Services',        552.15,  548.30),
    (10, 'ADANIENT',   'Adani Enterprises',        'Conglomerate',      3178.90, 3204.60),
    (11, 'ZOMATO',     'Zomato',                   'Consumer Internet',  254.35,  249.80),
    (12, 'DMART',      'Avenue Supermarts',        'Retail',            4512.60, 4530.15);

-- ---------------------------------------------------------------------------
-- Replay the trading history. Each executed order is immediately followed
-- by its fill so trg_order_validate sees the correct margin/holdings and
-- trg_trade_settle keeps positions and ledgers in sync at every step.
-- ---------------------------------------------------------------------------

-- Aarav Sharma (101): builds RELIANCE + INFY, books partial profit on RELIANCE.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5001, 101, 1, 'BUY', 40, 2840.50, 'PENDING', NOW() - INTERVAL 9 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9001, 5001, 40, 2840.50, NOW() - INTERVAL 9 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5002, 101, 3, 'BUY', 40, 1855.00, 'PENDING', NOW() - INTERVAL 8 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9002, 5002, 40, 1855.00, NOW() - INTERVAL 8 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5003, 101, 1, 'SELL', 15, 2861.00, 'PENDING', NOW() - INTERVAL 4 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9003, 5003, 15, 2861.00, NOW() - INTERVAL 4 DAY);

-- Priya Nair (102): conservative IT + FMCG book.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5004, 102, 2, 'BUY', 25, 4098.00, 'PENDING', NOW() - INTERVAL 9 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9004, 5004, 25, 4098.00, NOW() - INTERVAL 9 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5005, 102, 8, 'BUY', 120, 462.30, 'PENDING', NOW() - INTERVAL 7 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9005, 5005, 120, 462.30, NOW() - INTERVAL 7 DAY);

-- Rohan Mehta (103): banking-heavy book on the biggest ledger.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5006, 103, 4, 'BUY', 60, 1633.20, 'PENDING', NOW() - INTERVAL 8 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9006, 5006, 60, 1633.20, NOW() - INTERVAL 8 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5007, 103, 6, 'BUY', 90, 806.10, 'PENDING', NOW() - INTERVAL 6 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9007, 5007, 90, 806.10, NOW() - INTERVAL 6 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5008, 103, 5, 'BUY', 50, 1181.75, 'PENDING', NOW() - INTERVAL 3 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9008, 5008, 50, 1181.75, NOW() - INTERVAL 3 DAY);

-- Sneha Kulkarni (104): trades Tata Motors, trims into strength.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5009, 104, 7, 'BUY', 55, 1038.40, 'PENDING', NOW() - INTERVAL 7 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9009, 5009, 55, 1038.40, NOW() - INTERVAL 7 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5010, 104, 7, 'SELL', 15, 1052.80, 'PENDING', NOW() - INTERVAL 2 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9010, 5010, 15, 1052.80, NOW() - INTERVAL 2 DAY);

-- Vikram Rao (105): small-ticket consumer names.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5011, 105, 11, 'BUY', 200, 251.90, 'PENDING', NOW() - INTERVAL 6 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9011, 5011, 200, 251.90, NOW() - INTERVAL 6 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5012, 105, 9, 'BUY', 45, 549.60, 'PENDING', NOW() - INTERVAL 5 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9012, 5012, 45, 549.60, NOW() - INTERVAL 5 DAY);

-- Ananya Iyer (106): large free margin -- this account backs the
-- transaction-lab scenarios.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5013, 106, 1, 'BUY', 35, 2849.00, 'PENDING', NOW() - INTERVAL 5 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9013, 5013, 35, 2849.00, NOW() - INTERVAL 5 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5014, 106, 3, 'BUY', 25, 1861.20, 'PENDING', NOW() - INTERVAL 3 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9014, 5014, 25, 1861.20, NOW() - INTERVAL 3 DAY);

-- Kabir Malhotra (107): single banking position.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5015, 107, 5, 'BUY', 30, 1185.30, 'PENDING', NOW() - INTERVAL 4 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9015, 5015, 30, 1185.30, NOW() - INTERVAL 4 DAY);

-- Divya Pillai (108): high-value retail + IT.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5016, 108, 12, 'BUY', 12, 4488.10, 'PENDING', NOW() - INTERVAL 6 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9016, 5016, 12, 4488.10, NOW() - INTERVAL 6 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5017, 108, 2, 'BUY', 20, 4110.65, 'PENDING', NOW() - INTERVAL 2 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9017, 5017, 20, 4110.65, NOW() - INTERVAL 2 DAY);

-- Arjun Bose (109): FMCG + auto mix.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5018, 109, 8, 'BUY', 100, 464.10, 'PENDING', NOW() - INTERVAL 5 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9018, 5018, 100, 464.10, NOW() - INTERVAL 5 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5019, 109, 7, 'BUY', 30, 1041.00, 'PENDING', NOW() - INTERVAL 3 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9019, 5019, 30, 1041.00, NOW() - INTERVAL 3 DAY);

-- Meera Krishnan (110): deliberately over-leveraged on a small ledger.
-- After these fills her free margin sits far below the 25% maintenance
-- requirement, so sp_scan_margin_calls at the bottom raises a call.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5020, 110, 6, 'BUY', 60, 809.50, 'PENDING', NOW() - INTERVAL 8 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9020, 5020, 60, 809.50, NOW() - INTERVAL 8 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5021, 110, 11, 'BUY', 70, 253.10, 'PENDING', NOW() - INTERVAL 7 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9021, 5021, 70, 253.10, NOW() - INTERVAL 7 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5022, 110, 7, 'BUY', 55, 1040.20, 'PENDING', NOW() - INTERVAL 6 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9022, 5022, 55, 1040.20, NOW() - INTERVAL 6 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5023, 110, 9, 'BUY', 90, 550.75, 'PENDING', NOW() - INTERVAL 5 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9023, 5023, 90, 550.75, NOW() - INTERVAL 5 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5024, 110, 5, 'BUY', 30, 1187.90, 'PENDING', NOW() - INTERVAL 4 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9024, 5024, 30, 1187.90, NOW() - INTERVAL 4 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5025, 110, 1, 'BUY', 25, 2852.30, 'PENDING', NOW() - INTERVAL 2 DAY);
INSERT INTO trade (trade_id, order_id, qty, price, executed_at)
    VALUES (9025, 5025, 25, 2852.30, NOW() - INTERVAL 2 DAY);

-- A couple of resting / withdrawn orders so the blotter shows every state.
INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5026, 103, 2, 'BUY', 10, 4080.00, 'PENDING', NOW() - INTERVAL 1 DAY);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5027, 109, 8, 'SELL', 20, 470.00, 'PENDING', NOW() - INTERVAL 6 HOUR);

INSERT INTO orders (order_id, account_id, stock_id, side, qty, price, status, placed_at)
    VALUES (5028, 105, 3, 'BUY', 15, 1850.00, 'PENDING', NOW() - INTERVAL 2 DAY);
UPDATE orders SET status = 'CANCELLED' WHERE order_id = 5028;

-- ---------------------------------------------------------------------------
-- Post-trade activity through the stored procedures
-- ---------------------------------------------------------------------------

-- Sneha tops up after her Tata Motors buy; Priya takes some cash out.
CALL sp_cash_deposit(104, 50000.00);
CALL sp_cash_withdraw(102, 25000.00);

-- One historical, already-settled margin call for the records.
INSERT INTO margin_call (call_id, account_id, amount, deadline, status, created_at)
    VALUES (701, 104, 35000.00, CURDATE() - INTERVAL 12 DAY, 'RESOLVED',
            NOW() - INTERVAL 15 DAY);

-- Two market ticks: fills price_history via trigger.
CALL sp_tick_prices();
CALL sp_tick_prices();

-- Maintenance sweep -- expected to flag account 110.
CALL sp_scan_margin_calls(@calls_raised);

INSERT INTO audit_log (category, ref_id, status, message)
VALUES ('CLIENT', NULL, 'SUCCESS', 'Seed data loaded: 10 clients, 12 stocks, trading history replayed');
