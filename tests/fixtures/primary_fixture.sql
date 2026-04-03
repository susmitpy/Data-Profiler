CREATE TABLE customers (
  id INTEGER PRIMARY KEY,
  name TEXT,
  age INTEGER,
  city TEXT
);

INSERT INTO customers (name, age, city) VALUES
  ('Alice', 30, 'NYC'),
  ('Bob', NULL, 'SF'),
  ('Alice', 30, NULL);

CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  event_date TEXT,
  amount REAL
);

INSERT INTO events (event_date, amount) VALUES
  ('2024-01-01', 10.5),
  ('2024-02-01', 12.0),
  (NULL, NULL);

CREATE TABLE empty_table (
  id INTEGER,
  note TEXT
);
