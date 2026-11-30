CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS products (
    id BIGSERIAL PRIMARY KEY,
    sku VARCHAR(64) UNIQUE NOT NULL,
    name VARCHAR(160) NOT NULL,
    stock INT NOT NULL,
    price_cents INT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS orders (
    id BIGSERIAL PRIMARY KEY,
    order_no VARCHAR(64) UNIQUE NOT NULL,
    user_id INT NOT NULL,
    product_id BIGINT NOT NULL REFERENCES products(id),
    status VARCHAR(32) NOT NULL,
    region VARCHAR(32) NOT NULL,
    amount_cents INT NOT NULL,
    payload TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_orders_region_status ON orders(region, status);
CREATE INDEX IF NOT EXISTS idx_orders_created_at ON orders(created_at DESC);
-- Intentionally omit trigram/text index on orders(payload) so F01 full-table LIKE scan is measurable.

CREATE TABLE IF NOT EXISTS incident_audit_logs (
    id BIGSERIAL PRIMARY KEY,
    incident_id VARCHAR(64) NOT NULL,
    action VARCHAR(64) NOT NULL,
    actor VARCHAR(64) NOT NULL,
    params_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    outcome VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Seed 500 products with generous stock for chaos bursts
INSERT INTO products (sku, name, stock, price_cents)
SELECT
    'SKU-' || LPAD(i::text, 4, '0'),
    'Sentinel Hardware Item #' || i,
    500000,
    1000 + (i % 50) * 100
FROM generate_series(1, 500) AS s(i)
ON CONFLICT (sku) DO NOTHING;

-- Seed 50,000 orders if empty
INSERT INTO orders (order_no, user_id, product_id, status, region, amount_cents, payload, created_at)
SELECT
    'ORD-' || LPAD(i::text, 7, '0'),
    1000 + (i % 2000),
    1 + ((i - 1) % 500),
    (ARRAY['PAID', 'SHIPPED', 'COMPLETED', 'PENDING'])[1 + (i % 4)],
    (ARRAY['cn-east', 'cn-north', 'cn-south', 'cn-west'])[1 + (i % 4)],
    1500 + (i % 200) * 50,
    'item_summary=sentinel-bundle-' || i || ';channel=' || (ARRAY['web', 'app', 'mini'])[1 + (i % 3)] || ';note=regular_fulfillment_' || (i % 97),
    NOW() - ((i % 720) || ' minutes')::interval
FROM generate_series(1, 50000) AS s(i)
ON CONFLICT (order_no) DO NOTHING;
