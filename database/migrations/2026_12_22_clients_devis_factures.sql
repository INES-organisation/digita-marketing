-- Clients et prospects, devis et factures par INES, documents et espace client (22/12/2026, repris de POLYServices).
-- Appliquer : python tools/apply_sql.py <url> ../database/migrations/2026_12_22_clients_devis_factures.sql (idempotent)

-- Fiches clients et prospects de l'admin. ines_contact_id : contact INES correspondant (étiquette « DIGITA »).
-- portal_token : espace du client sans inscription (/espace/<jeton>).
CREATE TABLE IF NOT EXISTS crm_clients (
    id              SERIAL PRIMARY KEY,
    kind            VARCHAR(10) NOT NULL DEFAULT 'client' CHECK (kind IN ('client', 'prospect')),
    name            VARCHAR(120) NOT NULL,
    company         VARCHAR(120) NOT NULL DEFAULT '',
    email           VARCHAR(255) NOT NULL DEFAULT '',
    phone           VARCHAR(30) NOT NULL DEFAULT '',
    commune         VARCHAR(80) NOT NULL DEFAULT '',
    address         VARCHAR(255) NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    tags            VARCHAR(500) NOT NULL DEFAULT '',
    ines_contact_id VARCHAR(64),
    portal_token    VARCHAR(64),
    created_at      TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP),
    updated_at      TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP)
);
CREATE UNIQUE INDEX IF NOT EXISTS crm_clients_portal ON crm_clients (portal_token);
CREATE UNIQUE INDEX IF NOT EXISTS crm_clients_ines ON crm_clients (ines_contact_id);
CREATE INDEX IF NOT EXISTS crm_clients_email ON crm_clients (LOWER(email));

-- Fil d'une fiche : 'all' = vu par le client dans son espace, 'owner' = note privée de l'admin.
CREATE TABLE IF NOT EXISTS crm_client_events (
    id             SERIAL PRIMARY KEY,
    client_id      INTEGER NOT NULL REFERENCES crm_clients(id) ON DELETE CASCADE,
    kind           VARCHAR(10) NOT NULL DEFAULT 'message',
    author         VARCHAR(10) NOT NULL,
    body           TEXT NOT NULL,
    audience       VARCHAR(10) NOT NULL DEFAULT 'all' CHECK (audience IN ('all', 'owner')),
    read_owner_at  TIMESTAMP,
    read_client_at TIMESTAMP,
    created_at     TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP)
);
CREATE INDEX IF NOT EXISTS crm_client_events_client ON crm_client_events (client_id, created_at);

-- Documents d'une fiche (DIGITA_PRIVATE_DIR/fiches/<id>/, volume digita-storage), jamais servis en direct.
CREATE TABLE IF NOT EXISTS crm_client_documents (
    id          SERIAL PRIMARY KEY,
    client_id   INTEGER NOT NULL REFERENCES crm_clients(id) ON DELETE CASCADE,
    kind        VARCHAR(20) NOT NULL DEFAULT 'autre',
    title       VARCHAR(200) NOT NULL,
    file_name   VARCHAR(120) NOT NULL,
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    audience    VARCHAR(10) NOT NULL DEFAULT 'all' CHECK (audience IN ('all', 'owner')),
    uploaded_by VARCHAR(10) NOT NULL,
    created_at  TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP)
);
CREATE INDEX IF NOT EXISTS crm_client_documents_client ON crm_client_documents (client_id);

-- Devis et factures rangés dans INES (référence, numérotation comprise), copie ici pour l'affichage, tenue à
-- jour par le webhook signé d'INES. share_token : page publique /document/<jeton> (lire, télécharger, signer).
CREATE TABLE IF NOT EXISTS billing_docs (
    id          SERIAL PRIMARY KEY,
    ines_id     VARCHAR(36) NOT NULL UNIQUE,
    kind        VARCHAR(8) NOT NULL CHECK (kind IN ('devis', 'facture')),
    client_id   INTEGER REFERENCES crm_clients(id) ON DELETE SET NULL,
    source_id   INTEGER REFERENCES billing_docs(id) ON DELETE SET NULL,
    stage       VARCHAR(10),
    number      VARCHAR(40) NOT NULL DEFAULT '',
    title       VARCHAR(200) NOT NULL DEFAULT '',
    amount_ht   NUMERIC(10, 2) NOT NULL DEFAULT 0,
    amount_ttc  NUMERIC(10, 2) NOT NULL DEFAULT 0,
    amount_paid NUMERIC(10, 2) NOT NULL DEFAULT 0,
    status      VARCHAR(20) NOT NULL DEFAULT 'brouillon',
    public_url  VARCHAR(300) NOT NULL DEFAULT '',
    share_token VARCHAR(64),
    created_by  VARCHAR(10) NOT NULL DEFAULT 'admin',
    created_at  TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP),
    updated_at  TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP)
);
CREATE UNIQUE INDEX IF NOT EXISTS billing_docs_share ON billing_docs (share_token);
CREATE INDEX IF NOT EXISTS billing_docs_client ON billing_docs (client_id);

-- Synchros vers INES en échec : rejouées par la tâche « outbox » (cron d'INES, toutes les 5 minutes).
CREATE TABLE IF NOT EXISTS ines_outbox (
    id         SERIAL PRIMARY KEY,
    kind       VARCHAR(20) NOT NULL,
    payload    JSONB NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    next_at    TIMESTAMP NOT NULL DEFAULT date_trunc('second', LOCALTIMESTAMP),
    last_error TEXT,
    done_at    TIMESTAMP,
    created_at TIMESTAMP DEFAULT date_trunc('second', LOCALTIMESTAMP)
);
CREATE INDEX IF NOT EXISTS ines_outbox_due ON ines_outbox (next_at) WHERE done_at IS NULL;
