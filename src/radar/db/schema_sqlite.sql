PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    name TEXT NOT NULL UNIQUE,
    source_type TEXT NOT NULL CHECK (source_type IN ('mcp', 'library', 'api', 'manual')),
    base_url TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (now())
);

CREATE TABLE IF NOT EXISTS companies (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL UNIQUE,
    website TEXT,
    created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now())
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    company_id TEXT REFERENCES companies(id),
    title TEXT NOT NULL,
    title_normalized TEXT NOT NULL,
    location TEXT,
    location_normalized TEXT,
    country TEXT NOT NULL DEFAULT 'PE',
    city TEXT,
    work_mode TEXT CHECK (work_mode IN ('onsite', 'hybrid', 'remote', 'unknown')) DEFAULT 'unknown',
    employment_type TEXT,
    seniority TEXT,
    required_degree_min INTEGER,
    required_years_min INTEGER,
    description_raw TEXT,
    description_clean TEXT,
    salary_min REAL,
    salary_max REAL,
    salary_currency TEXT,
    salary_period TEXT,
    salary_source TEXT CHECK (salary_source IN ('direct_data', 'description', 'unknown')) DEFAULT 'unknown',
    published_at TEXT,
    detected_at TEXT NOT NULL DEFAULT (now()),
    expires_at TEXT,
    canonical_fingerprint TEXT NOT NULL,
    content_hash TEXT,
    duplicate_group_id TEXT,
    duplicate_status TEXT NOT NULL DEFAULT 'canonical' CHECK (duplicate_status IN ('canonical', 'candidate', 'merged')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now()),
    sector TEXT,
    sector_confidence REAL,
    relevance_tier TEXT NOT NULL DEFAULT 'out_of_focus' CHECK (relevance_tier IN ('core', 'adjacent', 'out_of_focus')),
    relevance_score REAL NOT NULL DEFAULT 0,
    relevance_evidence TEXT,
    hours_per_week REAL,
    schedule_text TEXT,
    analysis_facts TEXT,
    location_cache TEXT,
    application_status TEXT NOT NULL DEFAULT 'unknown' CHECK (application_status IN ('unknown', 'open', 'closed', 'expired')),
    application_checked_at TEXT,
    application_status_source TEXT NOT NULL DEFAULT 'unknown' CHECK (application_status_source IN ('unknown', 'source_page', 'source_payload', 'manual')),
    apply_type TEXT NOT NULL DEFAULT 'unknown' CHECK (apply_type IN ('native', 'easy_apply', 'external_ats', 'unknown'))
);

CREATE INDEX IF NOT EXISTS jobs_market_idx ON jobs (country, city, seniority, is_active);
CREATE INDEX IF NOT EXISTS jobs_published_idx ON jobs (published_at DESC);
CREATE INDEX IF NOT EXISTS jobs_fingerprint_idx ON jobs (canonical_fingerprint);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_fingerprint_unique_idx ON jobs (canonical_fingerprint);
CREATE INDEX IF NOT EXISTS jobs_sector_idx ON jobs (sector, is_active);
CREATE INDEX IF NOT EXISTS jobs_relevance_idx ON jobs (relevance_tier, relevance_score DESC, is_active);
CREATE INDEX IF NOT EXISTS jobs_application_status_idx ON jobs (application_status, published_at DESC);
CREATE INDEX IF NOT EXISTS jobs_visible_window_idx ON jobs (is_active, duplicate_status, published_at DESC, id, country, application_status);

CREATE TABLE IF NOT EXISTS job_sources (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL REFERENCES sources(id),
    external_id TEXT,
    source_url TEXT NOT NULL,
    first_seen_at TEXT NOT NULL DEFAULT (now()),
    last_seen_at TEXT NOT NULL DEFAULT (now()),
    raw_payload TEXT NOT NULL DEFAULT '{}',
    is_active INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (source_id, source_url)
);
CREATE INDEX IF NOT EXISTS job_sources_external_idx ON job_sources (source_id, external_id);

CREATE INDEX IF NOT EXISTS job_sources_job_seen_idx ON job_sources (job_id, last_seen_at DESC);

CREATE TABLE IF NOT EXISTS industrial_areas (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE,
    is_enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS job_areas (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    area_id TEXT NOT NULL REFERENCES industrial_areas(id),
    is_primary INTEGER NOT NULL DEFAULT 0,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    evidence TEXT,
    PRIMARY KEY (job_id, area_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS job_areas_one_primary_idx ON job_areas (job_id) WHERE is_primary = 1;

CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    name TEXT NOT NULL UNIQUE,
    normalized_name TEXT NOT NULL UNIQUE,
    category TEXT,
    is_enabled INTEGER NOT NULL DEFAULT 1,
    skill_type TEXT NOT NULL DEFAULT 'technical'
);

CREATE TABLE IF NOT EXISTS job_skills (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    skill_id TEXT NOT NULL REFERENCES skills(id),
    requirement_type TEXT NOT NULL DEFAULT 'unknown' CHECK (requirement_type IN ('required', 'preferred', 'desirable', 'unknown')),
    importance REAL CHECK (importance BETWEEN 0 AND 1),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    evidence TEXT,
    PRIMARY KEY (job_id, skill_id)
);

CREATE TABLE IF NOT EXISTS user_profile (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    name TEXT,
    education TEXT,
    target_roles TEXT NOT NULL DEFAULT '[]',
    preferred_locations TEXT NOT NULL DEFAULT '[]',
    preferred_work_modes TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT (now())
);

CREATE TABLE IF NOT EXISTS user_skills (
    profile_id TEXT NOT NULL REFERENCES user_profile(id) ON DELETE CASCADE,
    skill_id TEXT NOT NULL REFERENCES skills(id),
    level TEXT NOT NULL,
    evidence TEXT,
    interest TEXT,
    updated_at TEXT NOT NULL DEFAULT (now()),
    confidence REAL,
    last_verified_at TEXT,
    PRIMARY KEY (profile_id, skill_id)
);

CREATE TABLE IF NOT EXISTS job_scores (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    profile_id TEXT NOT NULL REFERENCES user_profile(id) ON DELETE CASCADE,
    algorithm_version TEXT NOT NULL,
    total_score REAL NOT NULL,
    area_score REAL NOT NULL,
    skills_score REAL NOT NULL,
    seniority_score REAL NOT NULL,
    education_score REAL NOT NULL,
    location_score REAL NOT NULL,
    preference_score REAL NOT NULL,
    strong_matches TEXT NOT NULL DEFAULT '[]',
    missing_skills TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    assessment TEXT NOT NULL DEFAULT '{}',
    computed_at TEXT NOT NULL DEFAULT (now()),
    PRIMARY KEY (job_id, profile_id)
);

CREATE TABLE IF NOT EXISTS job_observations (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source_id TEXT REFERENCES sources(id),
    observed_at TEXT NOT NULL DEFAULT (now()),
    content_hash TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    snapshot TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS job_observations_job_time_idx ON job_observations (job_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS job_observations_time_idx ON job_observations (observed_at DESC);

CREATE TABLE IF NOT EXISTS profile_versions (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    profile_id TEXT NOT NULL REFERENCES user_profile(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    change_reason TEXT,
    created_at TEXT NOT NULL DEFAULT (now()),
    UNIQUE (profile_id, version_number)
);

CREATE TABLE IF NOT EXISTS career_events (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    profile_id TEXT REFERENCES user_profile(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL CHECK (event_type IN ('employment', 'education', 'course', 'certification', 'project', 'interview', 'achievement', 'skill_update', 'goal_update', 'note')),
    title TEXT NOT NULL,
    description TEXT,
    started_on TEXT,
    ended_on TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS career_events_time_idx ON career_events (profile_id, started_on DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS applications (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    notes TEXT,
    applied_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (now()),
    personal_archived_at TEXT,
    rejected_at TEXT
);

CREATE TABLE IF NOT EXISTS application_events (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    application_id TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    notes TEXT,
    occurred_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS application_events_time_idx ON application_events (application_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS job_user_status (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'hidden' CHECK (status IN ('visible', 'hidden')),
    reason TEXT CHECK (reason IN ('closed', 'not_interested', 'applied', 'duplicate', 'other')),
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS job_user_status_hidden_idx ON job_user_status (status, updated_at DESC);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (now())
);

CREATE TABLE IF NOT EXISTS agent_usage (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    prompt_cache_hit_tokens INTEGER,
    duration_ms INTEGER,
    first_text_ms INTEGER,
    created_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS agent_usage_time_idx ON agent_usage (created_at DESC);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    title TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS conversations_updated_idx ON conversations (updated_at DESC);

CREATE TABLE IF NOT EXISTS agent_memories (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()), topic_key TEXT NOT NULL UNIQUE,
    memory_type TEXT NOT NULL DEFAULT 'preference', content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user', confidence REAL NOT NULL DEFAULT 1.0,
    is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now()), last_confirmed_at TEXT
);
CREATE INDEX IF NOT EXISTS agent_memories_active_idx ON agent_memories (is_active, updated_at DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS agent_memories_fts USING fts5(topic_key, content, content='agent_memories', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS agent_memories_ai AFTER INSERT ON agent_memories BEGIN INSERT INTO agent_memories_fts(rowid, topic_key, content) VALUES (new.rowid, new.topic_key, new.content); END;
CREATE TRIGGER IF NOT EXISTS agent_memories_ad AFTER DELETE ON agent_memories BEGIN INSERT INTO agent_memories_fts(agent_memories_fts, rowid, topic_key, content) VALUES ('delete', old.rowid, old.topic_key, old.content); END;
CREATE TRIGGER IF NOT EXISTS agent_memories_au AFTER UPDATE ON agent_memories BEGIN INSERT INTO agent_memories_fts(agent_memories_fts, rowid, topic_key, content) VALUES ('delete', old.rowid, old.topic_key, old.content); INSERT INTO agent_memories_fts(rowid, topic_key, content) VALUES (new.rowid, new.topic_key, new.content); END;

CREATE TABLE IF NOT EXISTS job_user_favorites (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS job_user_favorites_created_idx ON job_user_favorites (created_at DESC);

CREATE TABLE IF NOT EXISTS market_snapshots (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    snapshot_date TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    dimensions TEXT NOT NULL DEFAULT '{}',
    metric_value REAL NOT NULL,
    UNIQUE (snapshot_date, metric_name, dimensions)
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    source_id TEXT REFERENCES sources(id),
    query TEXT,
    context TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL DEFAULT (now()),
    finished_at TEXT,
    jobs_found INTEGER NOT NULL DEFAULT 0,
    jobs_created INTEGER NOT NULL DEFAULT 0,
    jobs_updated INTEGER NOT NULL DEFAULT 0,
    duplicates_detected INTEGER NOT NULL DEFAULT 0,
    errors TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'running'
);

-- Search provenance
CREATE TABLE IF NOT EXISTS job_discoveries (
    run_id TEXT NOT NULL REFERENCES ingestion_runs(id),
    job_id TEXT NOT NULL REFERENCES jobs(id),
    source_id TEXT NOT NULL REFERENCES sources(id),
    source_url TEXT NOT NULL,
    effective_query TEXT NOT NULL,
    page INTEGER,
    card_hash TEXT,
    detail_checked_at TEXT,
    PRIMARY KEY(run_id, source_id, source_url)
);
CREATE INDEX IF NOT EXISTS discoveries_job_idx ON job_discoveries(job_id);
CREATE INDEX IF NOT EXISTS discoveries_card_idx ON job_discoveries(source_id, source_url, detail_checked_at DESC);
-- End search provenance

CREATE TABLE IF NOT EXISTS job_requirements (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    job_id TEXT REFERENCES jobs(id) ON DELETE CASCADE,
    requirement_type TEXT NOT NULL,
    value TEXT NOT NULL,
    is_required INTEGER,
    confidence REAL,
    evidence TEXT
);

INSERT INTO industrial_areas(name, slug) VALUES
    ('Diseño y medición del trabajo', 'diseno-medicion-trabajo'),
    ('Investigación de operaciones y optimización', 'investigacion-operaciones-optimizacion'),
    ('Ingeniería económica y control', 'ingenieria-economica-control'),
    ('Facilities, energía y mantenimiento', 'facilities-energia-mantenimiento'),
    ('Calidad y confiabilidad', 'calidad-confiabilidad'),
    ('Ergonomía y factores humanos', 'ergonomia-factores-humanos'),
    ('Operaciones y productividad', 'operaciones-productividad'),
    ('Supply Chain, logística y compras', 'supply-chain-logistica-compras'),
    ('Ingeniería de gestión y proyectos', 'ingenieria-gestion-proyectos'),
    ('Seguridad y riesgos', 'seguridad-riesgos'),
    ('Información, analítica y sistemas', 'informacion-analitica-sistemas'),
    ('Diseño y manufactura', 'diseno-manufactura'),
    ('Diseño de producto y desarrollo', 'diseno-producto-desarrollo'),
    ('Ingeniería de sistemas', 'ingenieria-sistemas'),
    ('Otras', 'otras'),
    ('Ventas / Comercial', 'ventas-comercial')
ON CONFLICT(name) DO NOTHING;

INSERT INTO skills(name, normalized_name, category, skill_type) VALUES
    ('Excel', 'excel', 'herramienta', 'technical'),
    ('Power BI', 'power-bi', 'bi', 'technical'),
    ('SQL', 'sql', 'datos', 'technical'),
    ('Python', 'python', 'datos', 'technical'),
    ('PostgreSQL', 'postgresql', 'datos', 'technical'),
    ('SAP', 'sap', 'erp', 'technical'),
    ('RPA', 'rpa', 'automatizacion', 'technical'),
    ('Power Automate', 'power-automate', 'automatizacion', 'technical'),
    ('Tableau', 'tableau', 'bi', 'technical'),
    ('OR-Tools', 'or-tools', 'analitica', 'technical'),
    ('S&OP', 's-op', 'planeamiento', 'technical'),
    ('English', 'english', 'idioma', 'language'),
    ('Lean', 'lean', 'mejora', 'methodology'),
    ('Six Sigma', 'six-sigma', 'calidad', 'methodology'),
    ('Kaizen', 'kaizen', 'mejora', 'methodology'),
    ('VSM', 'vsm', 'mejora', 'methodology'),
    ('5S', '5s', 'mejora', 'methodology'),
    ('BPMN', 'bpmn', 'procesos', 'methodology'),
    ('Project Management', 'project-management', 'proyectos', 'methodology'),
    ('Scrum', 'scrum', 'proyectos', 'methodology'),
    ('Forecasting', 'forecasting', 'planeamiento', 'domain'),
    ('Optimization', 'optimization', 'analitica', 'domain'),
    ('Supply Chain', 'supply-chain', 'supply-chain', 'domain'),
    ('Inventory Management', 'inventory-management', 'supply-chain', 'domain'),
    ('Demand Planning', 'demand-planning', 'planeamiento', 'domain'),
    ('Comunicación', 'comunicacion', 'habilidad', 'soft'),
    ('Trabajo en equipo', 'trabajo-en-equipo', 'habilidad', 'soft'),
    ('Pensamiento analítico', 'pensamiento-analitico', 'habilidad', 'soft'),
    ('Resolución de problemas', 'resolucion-de-problemas', 'habilidad', 'soft'),
    ('Liderazgo', 'liderazgo', 'habilidad', 'soft'),
    ('Adaptabilidad', 'adaptabilidad', 'habilidad', 'soft'),
    ('Negociación', 'negociacion', 'habilidad', 'soft'),
    ('Proactividad', 'proactividad', 'habilidad', 'soft'),
    ('Atención al detalle', 'atencion-al-detalle', 'habilidad', 'soft'),
    ('Orientación al cliente', 'orientacion-al-cliente', 'habilidad', 'soft'),
    ('Toma de decisiones', 'toma-de-decisiones', 'habilidad', 'soft'),
    ('Colaboración', 'colaboracion', 'habilidad', 'soft')
ON CONFLICT(name) DO NOTHING;

INSERT INTO sources(name, source_type, base_url) VALUES
    ('Computrabajo', 'mcp', 'https://www.computrabajo.com.pe'),
    ('JobSpy/Indeed', 'library', 'https://www.indeed.com')
ON CONFLICT(name) DO NOTHING;

-- Independent market projections
CREATE TABLE IF NOT EXISTS job_market_classifications (
 job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 market_id TEXT NOT NULL, rules_hash TEXT NOT NULL, content_hash TEXT NOT NULL,
 relevance_tier TEXT NOT NULL, relevance_score REAL NOT NULL, relevance_evidence TEXT NOT NULL,
 areas TEXT NOT NULL, skills TEXT NOT NULL, computed_at TEXT NOT NULL DEFAULT (now()),
 PRIMARY KEY(job_id, market_id)
);
CREATE INDEX IF NOT EXISTS job_market_scope_idx ON job_market_classifications(market_id, relevance_tier, job_id);
CREATE TABLE IF NOT EXISTS job_market_scores (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    profile_id TEXT NOT NULL REFERENCES user_profile(id) ON DELETE CASCADE,
    market_id TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    total_score REAL NOT NULL,
    area_score REAL NOT NULL,
    skills_score REAL NOT NULL,
    seniority_score REAL NOT NULL,
    education_score REAL NOT NULL,
    location_score REAL NOT NULL,
    preference_score REAL NOT NULL,
    strong_matches TEXT NOT NULL DEFAULT '[]',
    missing_skills TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    assessment TEXT NOT NULL DEFAULT '{}',
    computed_at TEXT NOT NULL DEFAULT (now()),
    PRIMARY KEY (job_id, profile_id, market_id)
);
CREATE INDEX IF NOT EXISTS job_market_scores_lookup_idx ON job_market_scores (profile_id, market_id, total_score DESC);
CREATE INDEX IF NOT EXISTS jobs_active_canonical_pub_idx ON jobs(is_active, duplicate_status, published_at DESC);
CREATE TABLE IF NOT EXISTS market_search_profiles (
 market_id TEXT PRIMARY KEY, preferences TEXT NOT NULL DEFAULT '{}',
 version INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT (now())
);
-- End independent market projections

-- Agent pending write proposals
CREATE TABLE IF NOT EXISTS agent_pending_proposals (
    tool_call_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    arguments TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (now())
);
-- End agent pending proposals

-- Response-driven processes
CREATE TABLE IF NOT EXISTS processes (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    job_id TEXT UNIQUE REFERENCES jobs(id) ON DELETE SET NULL,
    source_application_id TEXT UNIQUE,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    stage TEXT NOT NULL DEFAULT 'contact' CHECK(stage IN ('contact','assessment','interview','offer','closed')),
    next_step TEXT,
    due_date TEXT,
    due_time TEXT,
    meeting_mode TEXT,
    recruiter TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (now()),
    updated_at TEXT NOT NULL DEFAULT (now()),
    archived_at TEXT,
    rejected_at TEXT
);
CREATE INDEX IF NOT EXISTS processes_stage_due_idx ON processes(stage, due_date);

-- One transactional revision shared by desktop, CLI and MCP processes.
CREATE TABLE IF NOT EXISTS tracking_revision (id INTEGER PRIMARY KEY CHECK (id=1), revision INTEGER NOT NULL);
INSERT OR IGNORE INTO tracking_revision VALUES (1, 0);
CREATE TRIGGER IF NOT EXISTS tracking_apps_insert AFTER INSERT ON applications BEGIN UPDATE tracking_revision SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS tracking_apps_update AFTER UPDATE ON applications BEGIN UPDATE tracking_revision SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS tracking_apps_delete AFTER DELETE ON applications BEGIN UPDATE tracking_revision SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS tracking_process_insert AFTER INSERT ON processes BEGIN UPDATE tracking_revision SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS tracking_process_update AFTER UPDATE ON processes BEGIN UPDATE tracking_revision SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS tracking_process_delete AFTER DELETE ON processes BEGIN UPDATE tracking_revision SET revision=revision+1; END;
-- End response-driven processes

-- Apply automation attempts
CREATE TABLE IF NOT EXISTS apply_attempts (
    id TEXT PRIMARY KEY DEFAULT (gen_random_uuid()),
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    portal TEXT,
    apply_type TEXT NOT NULL DEFAULT 'unknown' CHECK (apply_type IN ('native', 'easy_apply', 'external_ats', 'unknown')),
    status TEXT NOT NULL,
    detail TEXT,
    filled_json TEXT NOT NULL DEFAULT '[]',
    pending_json TEXT NOT NULL DEFAULT '[]',
    screenshot_path TEXT,
    target_url TEXT,
    created_at TEXT NOT NULL DEFAULT (now())
);
CREATE INDEX IF NOT EXISTS apply_attempts_job_idx ON apply_attempts (job_id, created_at DESC);
CREATE INDEX IF NOT EXISTS apply_attempts_created_idx ON apply_attempts (created_at DESC);
-- End apply automation attempts
