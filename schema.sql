-- Pilot schema. Run against a dedicated MySQL 8 test database before deployment.
CREATE TABLE IF NOT EXISTS establishments (
  permit_id CHAR(36) CHARACTER SET ascii PRIMARY KEY,
  name VARCHAR(255) NOT NULL,
  street_address VARCHAR(512) NOT NULL,
  county VARCHAR(100) NOT NULL,
  classification ENUM('verified_restaurant','excluded','unverified') NOT NULL DEFAULT 'unverified'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS inspections (
  inspection_id CHAR(36) CHARACTER SET ascii PRIMARY KEY,
  permit_id CHAR(36) CHARACTER SET ascii NOT NULL,
  inspection_date DATE NOT NULL,
  purpose VARCHAR(80) NOT NULL,
  score TINYINT UNSIGNED,
  failed BOOLEAN DEFAULT NULL,
  follow_up_required BOOLEAN DEFAULT NULL,
  status_evidence_url VARCHAR(1024),
  is_completed_reinspection BOOLEAN DEFAULT NULL,
  source_url VARCHAR(1024) NOT NULL,
  original_pdf_url VARCHAR(1024),
  checked_at_utc DATETIME NOT NULL,
  FOREIGN KEY (permit_id) REFERENCES establishments(permit_id),
  INDEX ix_permit_dates (permit_id, inspection_date),
  CHECK (score <= 100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS findings (
  inspection_id CHAR(36) CHARACTER SET ascii NOT NULL,
  ordinal INTEGER UNSIGNED NOT NULL,
  code VARCHAR(32) NOT NULL,
  description TEXT NOT NULL,
  inspector_note TEXT,
  official_weight DECIMAL(5,2),
  official_severity VARCHAR(80),
  corrected_on_site BOOLEAN DEFAULT NULL,
  official_repeat BOOLEAN DEFAULT NULL,
  PRIMARY KEY (inspection_id, ordinal),
  FOREIGN KEY (inspection_id) REFERENCES inspections(inspection_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE OR REPLACE VIEW restaurant_inspection_totals AS
SELECT e.permit_id, e.name, e.street_address, MIN(i.inspection_date) AS earliest_record,
       MAX(i.inspection_date) AS latest_record, COUNT(i.inspection_id) AS total_inspections,
       COUNT(CASE WHEN i.failed = TRUE AND i.follow_up_required = TRUE
                   AND i.is_completed_reinspection = FALSE
                   AND i.status_evidence_url IS NOT NULL THEN 1 END) AS confirmed_failures,
       COUNT(CASE WHEN i.is_completed_reinspection = TRUE THEN 1 END) AS completed_reinspections,
       COUNT(CASE WHEN i.is_completed_reinspection IS NULL OR
                      (i.is_completed_reinspection = FALSE AND
                        (i.failed IS NULL OR i.follow_up_required IS NULL OR
                         (i.failed = TRUE AND i.follow_up_required = TRUE AND i.status_evidence_url IS NULL)))
                   THEN 1 END) AS unverified_outcomes
FROM establishments e INNER JOIN inspections i ON i.permit_id = e.permit_id
WHERE e.classification = 'verified_restaurant'
GROUP BY e.permit_id, e.name, e.street_address;
