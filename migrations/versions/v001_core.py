"""Reproducible baseline: create absent legacy tables, preserve every existing row."""

TABLES = [
    """CREATE TABLE IF NOT EXISTS agencies (
        agency_id INT AUTO_INCREMENT PRIMARY KEY, agency_name VARCHAR(100) NOT NULL,
        address TEXT NOT NULL, contact_number VARCHAR(15), email VARCHAR(100), region VARCHAR(100),
        latitude DECIMAL(10,7), longitude DECIMAL(10,7), is_active BOOLEAN DEFAULT TRUE,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS admins (
        admin_id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(50) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL, full_name VARCHAR(100) NOT NULL, email VARCHAR(100),
        role ENUM('superadmin','agency_admin','viewer') DEFAULT 'viewer', agency_id INT,
        is_active BOOLEAN DEFAULT TRUE, last_login DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS consumers (
        consumer_id INT AUTO_INCREMENT PRIMARY KEY, full_name VARCHAR(100) NOT NULL, address TEXT NOT NULL,
        phone VARCHAR(15) NOT NULL UNIQUE, password_hash VARCHAR(255), email VARCHAR(100),
        consumer_type ENUM('domestic','essential','commercial') NOT NULL DEFAULT 'domestic',
        cylinder_quota INT DEFAULT 2, agency_id INT NOT NULL, is_active BOOLEAN DEFAULT TRUE,
        registered_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        kyc_status ENUM('unverified','pending','verified','rejected') DEFAULT 'unverified',
        kyc_doc_type VARCHAR(50), kyc_doc_num VARCHAR(50), kyc_submitted_at DATETIME,
        wallet_balance DECIMAL(10,2) DEFAULT 0, auto_refill_enabled BOOLEAN DEFAULT FALSE,
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS delivery_agents (
        agent_id INT AUTO_INCREMENT PRIMARY KEY, full_name VARCHAR(100) NOT NULL,
        phone VARCHAR(15) NOT NULL, agency_id INT NOT NULL, password_hash VARCHAR(255),
        is_active BOOLEAN DEFAULT TRUE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS bookings (
        booking_id INT AUTO_INCREMENT PRIMARY KEY, consumer_id INT NOT NULL, agency_id INT NOT NULL,
        cylinders_requested INT NOT NULL, booking_date DATE NOT NULL,
        status ENUM('pending','approved','allocated','cancelled') NOT NULL DEFAULT 'pending',
        cancellation_reason VARCHAR(255), agent_id INT, delivery_instructions TEXT,
        delivery_status VARCHAR(32) DEFAULT 'pending', delivered_at DATETIME,
        delivery_tier ENUM('standard','express') DEFAULT 'standard', priority_delivery_fee DECIMAL(10,2) DEFAULT 0,
        delivery_agent_rating INT, delivery_agent_feedback VARCHAR(255), qr_token VARCHAR(64),
        qr_generated_at DATETIME, qr_expires_at DATETIME, is_qr_used BOOLEAN DEFAULT FALSE,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        FOREIGN KEY(consumer_id) REFERENCES consumers(consumer_id),
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id),
        FOREIGN KEY(agent_id) REFERENCES delivery_agents(agent_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS supply_stock (
        stock_id INT AUTO_INCREMENT PRIMARY KEY, agency_id INT NOT NULL, cylinders_received INT NOT NULL,
        cylinders_available INT NOT NULL, cylinders_allocated INT NOT NULL DEFAULT 0, supply_date DATE NOT NULL,
        supplier_name VARCHAR(100), notes TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS priority_policies (
        policy_id INT AUTO_INCREMENT PRIMARY KEY, consumer_type VARCHAR(20) NOT NULL UNIQUE,
        priority_rank INT NOT NULL, max_cylinders INT NOT NULL, crisis_max INT NOT NULL,
        description VARCHAR(255), updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS booking_restrictions (
        consumer_type VARCHAR(20) PRIMARY KEY, min_gap_days INT NOT NULL DEFAULT 0,
        max_cylinders_month INT NOT NULL DEFAULT 10) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS crisis_events (
        crisis_id INT AUTO_INCREMENT PRIMARY KEY, agency_id INT NOT NULL, threshold_cylinders INT NOT NULL,
        is_active BOOLEAN DEFAULT TRUE, notes TEXT, triggered_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        resolved_at DATETIME, FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS allocations (
        allocation_id INT AUTO_INCREMENT PRIMARY KEY, booking_id INT NOT NULL, stock_id INT NOT NULL,
        cylinders_allocated INT NOT NULL, priority_score DECIMAL(12,4) NOT NULL,
        allocated_at DATETIME DEFAULT CURRENT_TIMESTAMP, allocated_by_admin INT,
        FOREIGN KEY(booking_id) REFERENCES bookings(booking_id), FOREIGN KEY(stock_id) REFERENCES supply_stock(stock_id),
        FOREIGN KEY(allocated_by_admin) REFERENCES admins(admin_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS shortage_alerts (
        alert_id INT AUTO_INCREMENT PRIMARY KEY, agency_id INT NOT NULL, demand_total INT NOT NULL,
        supply_total INT NOT NULL, alert_date DATE NOT NULL, is_resolved BOOLEAN DEFAULT FALSE,
        UNIQUE KEY uq_shortage_day(agency_id,alert_date), FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS invoices (
        invoice_id INT AUTO_INCREMENT PRIMARY KEY, invoice_number VARCHAR(40) NOT NULL UNIQUE,
        booking_id INT NOT NULL, consumer_id INT NOT NULL, agency_id INT NOT NULL,
        amount DECIMAL(10,2) NOT NULL, cgst DECIMAL(10,2) NOT NULL, sgst DECIMAL(10,2) NOT NULL,
        delivery_fee DECIMAL(10,2) NOT NULL, total_amount DECIMAL(10,2) NOT NULL,
        payment_method VARCHAR(20) NOT NULL,
        payment_status ENUM('pending','paid','refunded') DEFAULT 'pending', issued_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(booking_id), FOREIGN KEY(consumer_id) REFERENCES consumers(consumer_id),
        FOREIGN KEY(agency_id) REFERENCES agencies(agency_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS wallet_transactions (
        transaction_id INT AUTO_INCREMENT PRIMARY KEY, consumer_id INT NOT NULL, amount DECIMAL(10,2) NOT NULL,
        transaction_type ENUM('credit','debit') NOT NULL, description VARCHAR(255) NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(consumer_id) REFERENCES consumers(consumer_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS support_tickets (
        ticket_id INT AUTO_INCREMENT PRIMARY KEY, ticket_number VARCHAR(20) NOT NULL UNIQUE,
        consumer_id INT NOT NULL, booking_id INT, category VARCHAR(50) NOT NULL, subject VARCHAR(200) NOT NULL,
        description TEXT NOT NULL, priority VARCHAR(20) NOT NULL DEFAULT 'medium', status VARCHAR(20) DEFAULT 'open',
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        FOREIGN KEY(consumer_id) REFERENCES consumers(consumer_id), FOREIGN KEY(booking_id) REFERENCES bookings(booking_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS delivery_chats (
        chat_id INT AUTO_INCREMENT PRIMARY KEY, booking_id INT NOT NULL, sender_type VARCHAR(20) NOT NULL,
        sender_name VARCHAR(100) NOT NULL, message TEXT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(booking_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS qr_codes (
        id INT AUTO_INCREMENT PRIMARY KEY, booking_id INT NOT NULL UNIQUE, token VARCHAR(64) NOT NULL UNIQUE,
        qr_payload JSON NOT NULL, qr_image_b64 LONGTEXT, expires_at DATETIME NOT NULL,
        is_active BOOLEAN DEFAULT TRUE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(booking_id) REFERENCES bookings(booking_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS qr_scan_logs (
        id INT AUTO_INCREMENT PRIMARY KEY, qr_code_id INT NOT NULL, agent_id INT, action VARCHAR(30) NOT NULL,
        scan_result VARCHAR(20) NOT NULL, device_info VARCHAR(200), ip_address VARCHAR(45),
        scanned_at DATETIME DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(qr_code_id) REFERENCES qr_codes(id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS platform_events (
        event_id BIGINT AUTO_INCREMENT PRIMARY KEY, actor_type VARCHAR(20) NOT NULL, actor_id INT,
        action VARCHAR(100) NOT NULL, entity_type VARCHAR(60) NOT NULL, entity_id VARCHAR(100) NOT NULL,
        metadata JSON NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_event_entity(entity_type,entity_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS notifications (
        notification_id BIGINT AUTO_INCREMENT PRIMARY KEY, recipient_type VARCHAR(20) NOT NULL,
        recipient_id INT NOT NULL, title VARCHAR(200) NOT NULL, message TEXT NOT NULL, booking_id INT,
        is_read BOOLEAN NOT NULL DEFAULT FALSE, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_notification_owner(recipient_type,recipient_id,is_read)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS password_reset_tokens (
        token_hash CHAR(64) PRIMARY KEY, actor_type VARCHAR(20) NOT NULL, actor_id INT NOT NULL,
        expires_at DATETIME NOT NULL, used_at DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_reset_actor(actor_type,actor_id)) ENGINE=InnoDB""",
    """CREATE TABLE IF NOT EXISTS policy_versions (
        version_id BIGINT AUTO_INCREMENT PRIMARY KEY, consumer_type VARCHAR(20) NOT NULL,
        admin_id INT NOT NULL, policy JSON NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP) ENGINE=InnoDB""",
]


def migrate(execute_query, add_column, add_index):
    for statement in TABLES:
        execute_query(statement, fetch=False)
    for table in ("admins", "consumers", "delivery_agents"):
        add_column(table, "password_changed_at", "DATETIME(6) NULL")
    # Earlier deployments ran different subsets of the historical one-off scripts.
    for table, columns in {
        "consumers": {"password_hash":"VARCHAR(255) NULL","email":"VARCHAR(100) NULL",
                      "kyc_status":"VARCHAR(20) NOT NULL DEFAULT 'unverified'",
                      "kyc_doc_type":"VARCHAR(50) NULL","kyc_doc_num":"VARCHAR(50) NULL",
                      "kyc_submitted_at":"DATETIME NULL","wallet_balance":"DECIMAL(10,2) DEFAULT 0",
                      "auto_refill_enabled":"BOOLEAN DEFAULT FALSE"},
        "delivery_agents": {"password_hash":"VARCHAR(255) NULL"},
        "bookings": {"agent_id":"INT NULL","delivery_tier":"VARCHAR(20) DEFAULT 'standard'",
                     "priority_delivery_fee":"DECIMAL(10,2) DEFAULT 0","cancellation_reason":"VARCHAR(255) NULL"},
        "agencies": {"latitude":"DECIMAL(10,7) NULL","longitude":"DECIMAL(10,7) NULL"},
    }.items():
        for column,definition in columns.items():
            add_column(table,column,definition)
    for kind, rank, maximum, crisis in (("domestic",1,2,2),("essential",2,5,2),("commercial",3,10,0)):
        execute_query("INSERT IGNORE INTO priority_policies(consumer_type,priority_rank,max_cylinders,crisis_max) VALUES (%s,%s,%s,%s)", (kind,rank,maximum,crisis), fetch=False)
        execute_query("INSERT IGNORE INTO booking_restrictions(consumer_type,min_gap_days,max_cylinders_month) VALUES (%s,%s,%s)", (kind,15 if kind == "domestic" else 0,2 if kind == "domestic" else 20), fetch=False)
    add_index("bookings", "idx_booking_agency_state", ["agency_id","status"])
    add_index("bookings", "idx_booking_consumer_state", ["consumer_id","status"])
    add_index("supply_stock", "idx_stock_agency_date", ["agency_id","supply_date"])
    # Views are derived from existing data; no simulated operational values.
    execute_query("""CREATE OR REPLACE VIEW vw_agency_stock AS
        SELECT a.agency_id,a.agency_name,a.region,
        COALESCE(SUM(s.cylinders_received),0) AS total_received,
        COALESCE(SUM(s.cylinders_available),0) AS available_cylinders,
        COALESCE(SUM(s.cylinders_available),0) AS total_available,
        COALESCE(SUM(s.cylinders_allocated),0) AS total_allocated
        FROM agencies a LEFT JOIN supply_stock s ON s.agency_id=a.agency_id
        GROUP BY a.agency_id,a.agency_name,a.region""", fetch=False)
    execute_query("""CREATE OR REPLACE VIEW vw_priority_queue AS
        SELECT b.*,c.full_name AS consumer_name,c.consumer_type,p.priority_rank,
        p.priority_rank-0.02*GREATEST(0,DATEDIFF(CURDATE(),b.booking_date)) AS effective_priority
        FROM bookings b JOIN consumers c ON b.consumer_id=c.consumer_id
        JOIN priority_policies p ON p.consumer_type=c.consumer_type WHERE b.status='pending'""", fetch=False)
    execute_query("""CREATE OR REPLACE VIEW vw_demand_supply_report AS
        SELECT a.agency_id,a.agency_name,c.consumer_type,
        COALESCE(SUM(CASE WHEN b.status='pending' THEN b.cylinders_requested ELSE 0 END),0) AS demand_total,
        (SELECT COALESCE(SUM(s.cylinders_available),0) FROM supply_stock s WHERE s.agency_id=a.agency_id) AS supply_total
        FROM agencies a LEFT JOIN consumers c ON c.agency_id=a.agency_id
        LEFT JOIN bookings b ON b.consumer_id=c.consumer_id GROUP BY a.agency_id,a.agency_name,c.consumer_type""", fetch=False)
