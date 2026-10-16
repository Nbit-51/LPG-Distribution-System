"""Private metadata only; bytes are kept outside the public/static tree."""


def migrate(execute_query, add_column, add_index):
    execute_query("""CREATE TABLE IF NOT EXISTS verification_documents (
        document_id BIGINT AUTO_INCREMENT PRIMARY KEY,
        actor_type VARCHAR(16) NOT NULL, actor_id INT NOT NULL, agency_id INT NOT NULL,
        document_type VARCHAR(32) NOT NULL, storage_key VARCHAR(80) NOT NULL UNIQUE,
        mime_type VARCHAR(32) NOT NULL, sha256 CHAR(64) NOT NULL, size_bytes INT NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (agency_id) REFERENCES agencies(agency_id),
        CHECK (actor_type IN ('consumer','agent')),
        CHECK (mime_type IN ('image/jpeg','image/png')),
        CHECK (size_bytes > 0 AND size_bytes <= 4194304)
    ) ENGINE=InnoDB""", fetch=False)
    add_index("verification_documents", "ix_verification_document_owner", ["actor_type", "actor_id", "agency_id"])
