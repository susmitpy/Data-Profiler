CREATE TABLE products (
  id INTEGER PRIMARY KEY,
  sku VARCHAR,
  price DOUBLE,
  created_at TIMESTAMP,
  is_active BOOLEAN
);

COMMENT ON TABLE products IS 'Product catalog table';
COMMENT ON COLUMN products.price IS 'Current unit price';

INSERT INTO products (id, sku, price, created_at, is_active) VALUES
  (1, 'A-100', 10.5, '2024-01-01 10:00:00', TRUE),
  (2, 'A-100', NULL, NULL, TRUE),
  (3, 'B-200', 15.0, '2024-01-02 10:00:00', FALSE);

CREATE TABLE events_duck (
  id BIGINT,
  event_date DATE,
  event_time TIME,
  payload BLOB
);

INSERT INTO events_duck (id, event_date, event_time, payload) VALUES
  (10, DATE '2024-02-01', TIME '12:01:00', NULL),
  (11, NULL, NULL, NULL);

CREATE TABLE empty_duck (
  id INTEGER,
  notes VARCHAR
);
