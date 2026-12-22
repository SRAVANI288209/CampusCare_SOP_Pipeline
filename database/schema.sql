CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
  project_id TEXT PRIMARY KEY,
  project_name TEXT NOT NULL,
  sop_title TEXT NOT NULL,
  organization_type TEXT NOT NULL,
  target_audience TEXT NOT NULL,
  jurisdiction TEXT NOT NULL,
  sop_scope TEXT NOT NULL,
  required_chapters_json TEXT NOT NULL,
  additional_requirements TEXT DEFAULT '',
  roles_json TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT 'mock',
  model TEXT NOT NULL DEFAULT 'mock-deterministic-v1',
  output_format TEXT NOT NULL DEFAULT 'all',
  mock_mode INTEGER NOT NULL DEFAULT 1,
  scenario_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  project_id TEXT,
  scenario_id TEXT,
  scenario_json TEXT,
  provider TEXT,
  model TEXT,
  status TEXT,
  started_at TEXT,
  finished_at TEXT,
  config_json TEXT,
  sop_title TEXT DEFAULT '',
  mock_mode INTEGER DEFAULT 1,
  require_human_review INTEGER DEFAULT 0,
  human_review_status TEXT DEFAULT 'PENDING',
  reviewer TEXT DEFAULT '',
  reviewer_comments TEXT DEFAULT '',
  reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  run_id TEXT,
  task_id TEXT,
  agent_id TEXT,
  state TEXT,
  attempts INTEGER DEFAULT 0,
  depends_on TEXT,
  spec_json TEXT,
  output_json TEXT,
  evidence_json TEXT,
  validation_json TEXT,
  errors_json TEXT,
  metadata_json TEXT,
  prompt_tokens INTEGER DEFAULT 0,
  completion_tokens INTEGER DEFAULT 0,
  cost REAL DEFAULT 0,
  duration_s REAL DEFAULT 0,
  start_time TEXT,
  completion_time TEXT,
  validation_result TEXT DEFAULT '',
  PRIMARY KEY (run_id, task_id)
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  task_id TEXT,
  ts TEXT,
  event_type TEXT,
  detail_json TEXT
);

CREATE TABLE IF NOT EXISTS execution_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  task_id TEXT DEFAULT '-',
  agent_id TEXT DEFAULT '-',
  ts TEXT NOT NULL,
  level TEXT NOT NULL,
  message TEXT NOT NULL,
  details_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS transcripts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  task_id TEXT,
  agent_id TEXT,
  ts TEXT,
  tag TEXT,
  provider TEXT,
  model TEXT,
  system_prompt TEXT,
  prompt TEXT,
  response TEXT,
  prompt_tokens INTEGER,
  completion_tokens INTEGER,
  cost REAL,
  error TEXT
);

CREATE TABLE IF NOT EXISTS escalations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  task_id TEXT,
  ts TEXT,
  reason TEXT,
  status TEXT DEFAULT 'OPEN'
);

CREATE TABLE IF NOT EXISTS scenarios (
  scenario_id TEXT PRIMARY KEY,
  name TEXT,
  scenario_json TEXT
);

CREATE TABLE IF NOT EXISTS research_sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  title TEXT NOT NULL,
  organization TEXT NOT NULL,
  publication_date TEXT DEFAULT '',
  publication_year TEXT,
  document_version TEXT,
  jurisdiction TEXT,
  url TEXT DEFAULT '',
  url_is_landing_page INTEGER DEFAULT 0,
  provision TEXT DEFAULT '',
  suggested_provision TEXT,
  related_claims_json TEXT DEFAULT '[]',
  verification_status TEXT NOT NULL DEFAULT 'unverified',
  evidence_type TEXT NOT NULL,
  flags_json TEXT DEFAULT '[]',
  reviewer_name TEXT,
  verified_at TEXT,
  review_notes TEXT,
  discovered_by TEXT DEFAULT 'registry',
  legal_review_confirmed INTEGER DEFAULT 0,
  legal_currency_notes TEXT,
  url_check_status TEXT,
  url_checked_at TEXT,
  notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS source_verification_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  previous_status TEXT,
  new_status TEXT NOT NULL,
  changed_by TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  reason TEXT DEFAULT '',
  provision TEXT DEFAULT '',
  url TEXT DEFAULT '',
  changed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
  document_id TEXT PRIMARY KEY,
  execution_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  title TEXT NOT NULL,
  version TEXT NOT NULL DEFAULT '1.0-DRAFT',
  format TEXT NOT NULL DEFAULT 'all',
  md_path TEXT DEFAULT '',
  json_path TEXT DEFAULT '',
  pdf_path TEXT DEFAULT '',
  validation_status TEXT DEFAULT 'PENDING',
  summary_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS validation_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  validation_score REAL NOT NULL DEFAULT 0.0,
  passed INTEGER NOT NULL DEFAULT 0,
  rubric_results_json TEXT DEFAULT '[]',
  missing_requirements_json TEXT DEFAULT '[]',
  citation_problems_json TEXT DEFAULT '[]',
  citation_warnings_json TEXT DEFAULT '[]',
  claim_traceability_json TEXT DEFAULT '[]',
  unverified_sources_json TEXT DEFAULT '[]',
  safety_flags_json TEXT DEFAULT '[]',
  contradictions_json TEXT DEFAULT '[]',
  feedback_json TEXT DEFAULT '[]',
  audit_report_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS human_reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  status TEXT NOT NULL,
  reviewer TEXT DEFAULT '',
  comments TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS release_reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  release_approved INTEGER NOT NULL DEFAULT 0,
  checks_json TEXT DEFAULT '[]',
  report_path TEXT DEFAULT '',
  summary TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sop_input_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id TEXT NOT NULL,
  execution_id TEXT DEFAULT '',
  action TEXT NOT NULL DEFAULT 'created',
  project_name TEXT NOT NULL,
  sop_title TEXT NOT NULL,
  organization_type TEXT NOT NULL,
  target_audience TEXT DEFAULT '',
  jurisdiction TEXT DEFAULT 'UNSPECIFIED',
  sop_scope TEXT DEFAULT '',
  required_chapters_json TEXT DEFAULT '[]',
  additional_requirements TEXT DEFAULT '',
  roles_json TEXT DEFAULT '[]',
  provider TEXT DEFAULT 'mock',
  model TEXT DEFAULT 'mock-deterministic-v1',
  output_format TEXT DEFAULT 'all',
  mock_mode INTEGER NOT NULL DEFAULT 1,
  entered_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rag_vectors (
  id TEXT PRIMARY KEY,
  collection TEXT NOT NULL,
  execution_id TEXT DEFAULT '',
  source_id TEXT DEFAULT '',
  vector_json TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sop_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  execution_id TEXT NOT NULL,
  project_id TEXT NOT NULL,
  version_number INTEGER NOT NULL,
  label TEXT DEFAULT '',
  avg_rubric_score REAL DEFAULT 0.0,
  validation_score REAL DEFAULT 0.0,
  audit_verdict TEXT DEFAULT '',
  chapters_json TEXT NOT NULL,
  rubric_results_json TEXT DEFAULT '[]',
  audit_report_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL
);
