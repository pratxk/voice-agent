-- Kgen Bank mock data. Demo "today" = 2026-11-21.
-- Featured callers (mobile / DOB):
--   Ravi Sharma    9876543210 / 1988-03-14  debit 4421 + credit 9012, lost-card story, one suspicious txn
--   Priya Nair     9123456780 / 1992-07-02  debit 7781 already temp-blocked, replacement possible after perm block
--   Arjun Mehta    9988776655 / 1979-12-25  credit 3307, disputed duplicate charge
--   Sneha Iyer     9000011122 / 1995-01-30  debit 5566 active, salary account

CREATE TABLE customers (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, mobile TEXT NOT NULL UNIQUE,
  dob TEXT NOT NULL, email TEXT, city TEXT
);
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
  type TEXT NOT NULL CHECK (type IN ('savings','current','salary')),
  number_last4 TEXT NOT NULL, balance_inr NUMERIC NOT NULL, status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE cards (
  id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
  account_id INTEGER REFERENCES accounts(id),
  kind TEXT NOT NULL CHECK (kind IN ('debit','credit')), last4 TEXT NOT NULL, network TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','temp_blocked','blocked')),
  blocked_reason TEXT, blocked_at TEXT, action_id TEXT UNIQUE,
  credit_limit_inr NUMERIC, outstanding_inr NUMERIC
);
CREATE TABLE transactions (
  id INTEGER PRIMARY KEY, account_id INTEGER REFERENCES accounts(id), card_id INTEGER REFERENCES cards(id),
  ts TEXT NOT NULL, merchant TEXT NOT NULL, amount_inr NUMERIC NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('debit','credit')), channel TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE disputes (
  id INTEGER PRIMARY KEY, txn_id INTEGER NOT NULL REFERENCES transactions(id), reason TEXT NOT NULL,
  status TEXT NOT NULL, ref TEXT NOT NULL, action_id TEXT UNIQUE, created_at TEXT NOT NULL
);
CREATE TABLE replacement_orders (
  id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL REFERENCES cards(id), fee_inr NUMERIC NOT NULL,
  eta TEXT NOT NULL, ref TEXT NOT NULL, action_id TEXT UNIQUE, created_at TEXT NOT NULL
);
CREATE TABLE tickets (
  id INTEGER PRIMARY KEY, domain TEXT NOT NULL, owner_id INTEGER, summary TEXT NOT NULL,
  ref TEXT NOT NULL, action_id TEXT UNIQUE, created_at TEXT NOT NULL
);

INSERT INTO customers VALUES
 (1,'Ravi Sharma','9876543210','1988-03-14','ravi.sharma@example.in','Bengaluru'),
 (2,'Priya Nair','9123456780','1992-07-02','priya.nair@example.in','Kochi'),
 (3,'Arjun Mehta','9988776655','1979-12-25','arjun.mehta@example.in','Mumbai'),
 (4,'Sneha Iyer','9000011122','1995-01-30','sneha.iyer@example.in','Chennai');

INSERT INTO accounts VALUES
 (1,1,'savings','2231',84250.50,'active'),
 (2,2,'savings','6610',15320.00,'active'),
 (3,3,'current','9054',412900.75,'active'),
 (4,4,'salary','1187',56780.00,'active');

INSERT INTO cards VALUES
 (1,1,1,'debit','4421','RuPay','active',NULL,NULL,NULL,NULL,NULL),
 (2,1,NULL,'credit','9012','Visa','active',NULL,NULL,NULL,150000,23410.00),
 (3,2,2,'debit','7781','Mastercard','temp_blocked','suspicious','2026-11-19 22:10',NULL,NULL,NULL),
 (4,3,NULL,'credit','3307','Visa','active',NULL,NULL,NULL,300000,88120.00),
 (5,4,4,'debit','5566','RuPay','active',NULL,NULL,NULL,NULL,NULL);

INSERT INTO transactions (account_id,card_id,ts,merchant,amount_inr,direction,channel,status) VALUES
 (1,1,'2026-11-21 09:42','Swiggy',412.00,'debit','card','success'),
 (1,1,'2026-11-21 08:05','UNKNOWN MERCHANT DELHI',18999.00,'debit','card','success'),
 (1,NULL,'2026-11-20 18:30','UPI to Kiran Rao',2500.00,'debit','upi','success'),
 (1,1,'2026-11-19 13:12','DMart Whitefield',3184.25,'debit','card','success'),
 (1,NULL,'2026-11-01 10:00','Salary - Infosys',95000.00,'credit','neft','success'),
 (NULL,2,'2026-11-18 20:45','Amazon India',5499.00,'debit','card','success'),
 (NULL,2,'2026-11-15 12:20','Indigo Airlines',11250.00,'debit','card','success'),
 (2,3,'2026-11-19 22:05','INTL ONLINE GAMING',7200.00,'debit','card','declined'),
 (2,3,'2026-11-18 11:30','Lulu Mall Kochi',2140.00,'debit','card','success'),
 (NULL,4,'2026-11-17 16:02','Croma Andheri',42990.00,'debit','card','success'),
 (NULL,4,'2026-11-17 16:03','Croma Andheri',42990.00,'debit','card','success'),
 (NULL,4,'2026-11-10 09:15','Taj Hotels',18450.00,'debit','card','success'),
 (4,5,'2026-11-20 19:40','Zomato',689.00,'debit','card','success'),
 (4,NULL,'2026-11-01 09:00','Salary - TCS',61000.00,'credit','neft','success');
