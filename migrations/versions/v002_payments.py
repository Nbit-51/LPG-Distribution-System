"""Additive sandbox financial records. Legacy balances are not trusted/imported."""


def migrate(execute_query, add_column, add_index):
    tables = [
        """CREATE TABLE IF NOT EXISTS wallet_accounts (
            consumer_id INT PRIMARY KEY, balance_paise BIGINT NOT NULL DEFAULT 0,
            currency CHAR(3) NOT NULL DEFAULT 'INR', updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id), CHECK (balance_paise >= 0)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS payments (
            payment_id BIGINT AUTO_INCREMENT PRIMARY KEY, reference VARCHAR(40) NOT NULL UNIQUE,
            consumer_id INT NOT NULL, agency_id INT NOT NULL, booking_id INT NULL,
            purpose VARCHAR(16) NOT NULL, mode VARCHAR(20) NOT NULL, amount_paise BIGINT NOT NULL,
            currency CHAR(3) NOT NULL DEFAULT 'INR', status VARCHAR(24) NOT NULL DEFAULT 'created',
            provider_order_id VARCHAR(100) NULL UNIQUE, provider_payment_id VARCHAR(100) NULL UNIQUE,
            idempotency_key VARCHAR(100) NOT NULL, failure_reason VARCHAR(255) NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP, settled_at DATETIME NULL,
            UNIQUE KEY uq_payment_request (consumer_id,idempotency_key), KEY ix_payments_agency (agency_id,status),
            FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id), FOREIGN KEY (agency_id) REFERENCES agencies(agency_id),
            FOREIGN KEY (booking_id) REFERENCES bookings(booking_id), CHECK (amount_paise > 0)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS wallet_ledger (
            ledger_id BIGINT AUTO_INCREMENT PRIMARY KEY, reference VARCHAR(40) NOT NULL UNIQUE,
            consumer_id INT NOT NULL, direction VARCHAR(8) NOT NULL, category VARCHAR(32) NOT NULL,
            amount_paise BIGINT NOT NULL, balance_after_paise BIGINT NOT NULL, status VARCHAR(16) NOT NULL DEFAULT 'posted',
            booking_id INT NULL, payment_id BIGINT NULL, idempotency_key VARCHAR(100) NOT NULL,
            description VARCHAR(255) NOT NULL, metadata JSON NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uq_ledger_request (consumer_id,idempotency_key), KEY ix_ledger_consumer (consumer_id,ledger_id),
            FOREIGN KEY (consumer_id) REFERENCES wallet_accounts(consumer_id), FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
            FOREIGN KEY (payment_id) REFERENCES payments(payment_id), CHECK (amount_paise > 0), CHECK (balance_after_paise >= 0),
            CHECK (direction IN ('credit','debit'))) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS refunds (
            refund_id BIGINT AUTO_INCREMENT PRIMARY KEY, reference VARCHAR(40) NOT NULL UNIQUE,
            payment_id BIGINT NULL UNIQUE, booking_id INT NOT NULL UNIQUE, consumer_id INT NOT NULL,
            amount_paise BIGINT NOT NULL, method VARCHAR(16) NOT NULL, status VARCHAR(24) NOT NULL DEFAULT 'pending',
            provider_refund_id VARCHAR(100) NULL UNIQUE, last_error VARCHAR(255) NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP, processed_at DATETIME NULL,
            FOREIGN KEY (payment_id) REFERENCES payments(payment_id), FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
            FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id), CHECK (amount_paise > 0)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS payment_webhook_events (
            event_id VARCHAR(120) PRIMARY KEY, event_type VARCHAR(64) NOT NULL,
            body_hash CHAR(64) NOT NULL, payment_id BIGINT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (payment_id) REFERENCES payments(payment_id)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS consumer_addresses (
            address_id INT AUTO_INCREMENT PRIMARY KEY, consumer_id INT NOT NULL,
            label VARCHAR(60) NOT NULL, address_line VARCHAR(500) NOT NULL, city VARCHAR(100) NOT NULL,
            postal_code VARCHAR(12) NOT NULL, is_default BOOLEAN NOT NULL DEFAULT FALSE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            KEY ix_address_consumer (consumer_id,is_active), FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS consumer_preferences (
            consumer_id INT PRIMARY KEY, in_app BOOLEAN NOT NULL DEFAULT TRUE, email BOOLEAN NOT NULL DEFAULT FALSE,
            sms BOOLEAN NOT NULL DEFAULT FALSE, refill_reminders BOOLEAN NOT NULL DEFAULT FALSE,
            FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id)) ENGINE=InnoDB""",
        """CREATE TABLE IF NOT EXISTS booking_history (
            history_id BIGINT AUTO_INCREMENT PRIMARY KEY, booking_id INT NOT NULL,
            event VARCHAR(60) NOT NULL, description VARCHAR(500) NOT NULL,
            actor_type VARCHAR(20) NOT NULL DEFAULT 'system', actor_id INT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP, KEY ix_history_booking (booking_id,history_id),
            FOREIGN KEY (booking_id) REFERENCES bookings(booking_id)) ENGINE=InnoDB""",
    ]
    for ddl in tables:
        execute_query(ddl, fetch=False)
    for column, definition in {
        "booking_reference": "VARCHAR(40) NULL", "idempotency_key": "VARCHAR(100) NULL",
        "request_hash": "CHAR(64) NULL", "cylinder_type": "VARCHAR(20) NOT NULL DEFAULT 'domestic'",
        "service_address": "VARCHAR(700) NULL", "address_id": "INT NULL",
        "delivery_preference": "VARCHAR(500) NULL", "payment_method": "VARCHAR(20) NOT NULL DEFAULT 'COD'",
        "payment_status": "VARCHAR(20) NOT NULL DEFAULT 'pending'", "total_paise": "BIGINT NULL",
        "delivery_agent_rating": "INT NULL", "delivery_agent_feedback": "VARCHAR(500) NULL",
    }.items():
        add_column("bookings", column, definition)
    add_index("bookings", "uq_booking_reference", "booking_reference", unique=True)
    add_index("bookings", "uq_booking_request", "consumer_id,idempotency_key", unique=True)
    add_index("bookings", "ix_booking_active_consumer", "consumer_id,status,delivery_status")
    for column in ("unit_price_paise", "subtotal_paise", "cgst_paise", "sgst_paise", "delivery_fee_paise", "total_paise"):
        add_column("invoices", column, "BIGINT NULL")
    add_column("invoices", "quantity", "INT NULL")
