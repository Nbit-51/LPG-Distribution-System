"""Delivery approval, assignments, verification, and shared support history."""


def migrate(execute_query, add_column, add_index):
    add_column("delivery_agents", "approval_status", "VARCHAR(20) NOT NULL DEFAULT 'pending'")
    add_column("delivery_agents", "availability", "TINYINT(1) NOT NULL DEFAULT 0")
    add_column("delivery_agents", "reviewed_by", "INT NULL")
    add_column("delivery_agents", "reviewed_at", "DATETIME NULL")
    add_column("delivery_agents", "review_reason", "VARCHAR(1000) NULL")
    add_column("bookings", "current_assignment_id", "INT NULL")
    add_column("bookings", "delivery_instructions", "TEXT NULL")
    add_column("bookings", "delivered_at", "DATETIME NULL")
    add_column("bookings", "delivery_status", "VARCHAR(32) DEFAULT 'pending'")
    execute_query("ALTER TABLE bookings MODIFY COLUMN delivery_status VARCHAR(32) DEFAULT 'pending'", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS delivery_assignments (
        assignment_id INT AUTO_INCREMENT PRIMARY KEY,
        booking_id INT NOT NULL, agency_id INT NOT NULL, agent_id INT NOT NULL,
        state VARCHAR(32) NOT NULL DEFAULT 'assigned',
        consumer_approval VARCHAR(20) NOT NULL DEFAULT 'pending',
        consumer_responded_at DATETIME NULL, approval_deadline DATETIME NULL,
        reason VARCHAR(1000) NULL, assigned_by INT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        delivered_at DATETIME NULL,
        FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id),
        FOREIGN KEY (agent_id) REFERENCES delivery_agents(agent_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS delivery_events (
        event_id INT AUTO_INCREMENT PRIMARY KEY, assignment_id INT NOT NULL,
        booking_id INT NOT NULL, from_state VARCHAR(32) NULL, to_state VARCHAR(32) NOT NULL,
        actor_type VARCHAR(20) NOT NULL, actor_id INT NOT NULL, reason VARCHAR(1000) NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (assignment_id) REFERENCES delivery_assignments(assignment_id),
        FOREIGN KEY (booking_id) REFERENCES bookings(booking_id)
    )""", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS delivery_verifications (
        verification_id INT AUTO_INCREMENT PRIMARY KEY, assignment_id INT NOT NULL,
        booking_id INT NOT NULL, consumer_id INT NOT NULL, nonce VARCHAR(64) NOT NULL,
        otp_hash CHAR(64) NOT NULL, qr_hash CHAR(64) NOT NULL UNIQUE,
        attempts INT NOT NULL DEFAULT 0, expires_at DATETIME NOT NULL,
        used_at DATETIME NULL, revoked_at DATETIME NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (assignment_id) REFERENCES delivery_assignments(assignment_id),
        FOREIGN KEY (booking_id) REFERENCES bookings(booking_id),
        FOREIGN KEY (consumer_id) REFERENCES consumers(consumer_id)
    )""", fetch=False)
    add_column("support_tickets", "agent_id", "INT NULL")
    add_column("support_tickets", "agency_id", "INT NULL")
    execute_query("ALTER TABLE support_tickets MODIFY COLUMN consumer_id INT NULL", fetch=False)
    execute_query("""CREATE TABLE IF NOT EXISTS support_messages (
        message_id INT AUTO_INCREMENT PRIMARY KEY, ticket_id INT NOT NULL,
        sender_type VARCHAR(20) NOT NULL, sender_id INT NOT NULL,
        message TEXT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (ticket_id) REFERENCES support_tickets(ticket_id)
    )""", fetch=False)
    add_index("delivery_agents", "ix_agents_approval_agency", ["agency_id", "approval_status", "availability"])
    # Conflicting legacy phone records must be reviewed, never silently deleted.
    duplicates = execute_query("SELECT phone FROM delivery_agents GROUP BY phone HAVING COUNT(*)>1 LIMIT 1")
    if duplicates:
        raise RuntimeError("Resolve duplicate delivery-agent phone records before applying v003; no records were removed.")
    add_index("delivery_agents", "uq_delivery_agent_phone", ["phone"], unique=True)
    add_index("delivery_assignments", "ix_assignment_agent_state", ["agent_id", "state"])
    add_index("delivery_assignments", "ix_assignment_booking", ["booking_id", "assignment_id"])
    add_index("delivery_verifications", "ix_verification_assignment", ["assignment_id", "verification_id"])
    add_index("support_tickets", "ix_support_agency", ["agency_id", "status"])
