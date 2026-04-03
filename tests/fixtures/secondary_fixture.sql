CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  status TEXT,
  total REAL
);

INSERT INTO orders (status, total) VALUES
  ('open', 100.0),
  ('open', 125.0),
  ('closed', NULL);
