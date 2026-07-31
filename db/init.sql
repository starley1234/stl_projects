CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS projects (
  id uuid PRIMARY KEY, name text NOT NULL, brief text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS engineering_nodes (
  id uuid PRIMARY KEY, project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  node_type text NOT NULL, name text NOT NULL, description text NOT NULL, properties jsonb NOT NULL DEFAULT '{}'::jsonb,
  embedding vector(768), created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS engineering_nodes_embedding_idx ON engineering_nodes USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS engineering_nodes_project_idx ON engineering_nodes(project_id);
CREATE TABLE IF NOT EXISTS engineering_edges (
  id uuid PRIMARY KEY, source_id uuid REFERENCES engineering_nodes(id) ON DELETE CASCADE,
  target_id uuid REFERENCES engineering_nodes(id) ON DELETE CASCADE,
  relation text NOT NULL, properties jsonb NOT NULL DEFAULT '{}'::jsonb, UNIQUE(source_id,target_id,relation));
CREATE TABLE IF NOT EXISTS decision_log (
 id uuid PRIMARY KEY, project_id uuid REFERENCES projects(id) ON DELETE CASCADE, job_id text,
 problem text NOT NULL, evidence jsonb NOT NULL DEFAULT '{}'::jsonb, decision text NOT NULL,
 change_set jsonb NOT NULL DEFAULT '{}'::jsonb, outcome text, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS decision_log_project_idx ON decision_log(project_id,created_at DESC);
CREATE TABLE IF NOT EXISTS ai_providers (
 id uuid PRIMARY KEY, name text NOT NULL UNIQUE, kind text NOT NULL CHECK(kind IN ('openai_compatible','openrouter')),
 base_url text NOT NULL, api_key_env text, enabled boolean NOT NULL DEFAULT true, is_default boolean NOT NULL DEFAULT false,
 default_model text, config jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS one_default_provider ON ai_providers ((is_default)) WHERE is_default;
CREATE TABLE IF NOT EXISTS engineering_annotations (
 id uuid PRIMARY KEY, project_id uuid REFERENCES projects(id) ON DELETE CASCADE, job_id text NOT NULL, kind text NOT NULL,
 point_mm jsonb NOT NULL, normal jsonb NOT NULL, payload jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS queued_jobs (
 id uuid PRIMARY KEY, kind text NOT NULL, payload jsonb NOT NULL, state text NOT NULL DEFAULT 'queued', result jsonb, error text,
 created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz);
CREATE INDEX IF NOT EXISTS queued_jobs_state_idx ON queued_jobs(state, created_at);
CREATE TABLE IF NOT EXISTS api_tokens (
 id uuid PRIMARY KEY, name text NOT NULL UNIQUE, token_hash text NOT NULL UNIQUE, role text NOT NULL CHECK(role IN ('viewer','engineer','admin')), enabled boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now(), last_used_at timestamptz);
ALTER TABLE ai_providers ADD COLUMN IF NOT EXISTS proxy_url text;
ALTER TABLE ai_providers ADD COLUMN IF NOT EXISTS proxy_env text;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS owner_token_id uuid REFERENCES api_tokens(id);
CREATE TABLE IF NOT EXISTS printer_profiles (id uuid PRIMARY KEY, name text NOT NULL UNIQUE, engine text NOT NULL, profile_path text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}'::jsonb, created_at timestamptz NOT NULL DEFAULT now());
-- Ontology: concise reusable parametric part nodes (curated by strong LLM or seeded).
CREATE TABLE IF NOT EXISTS ontology_nodes (
  id uuid PRIMARY KEY, name text NOT NULL, category text NOT NULL DEFAULT 'mechanical',
  description text NOT NULL, payload jsonb NOT NULL, embedding vector(768),
  status text NOT NULL DEFAULT 'draft', source text NOT NULL DEFAULT 'user', created_by text,
  validation jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(name, category));
CREATE INDEX IF NOT EXISTS ontology_nodes_embedding_idx ON ontology_nodes USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS ontology_nodes_category_idx ON ontology_nodes(category, name);
-- Ontology versioning & community trust (idempotent upgrades).
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS score integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS uses integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS builds_ok integer NOT NULL DEFAULT 0;
ALTER TABLE ontology_nodes ADD COLUMN IF NOT EXISTS builds_fail integer NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS ontology_versions (
  id uuid PRIMARY KEY,
  node_id uuid NOT NULL REFERENCES ontology_nodes(id) ON DELETE CASCADE,
  version integer NOT NULL,
  payload jsonb NOT NULL,
  description text NOT NULL,
  change_kind text NOT NULL DEFAULT 'update',
  changed_by text,
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(node_id, version));
CREATE INDEX IF NOT EXISTS ontology_versions_node_idx ON ontology_versions(node_id, version DESC);
CREATE TABLE IF NOT EXISTS ontology_votes (
  id uuid PRIMARY KEY,
  node_id uuid NOT NULL REFERENCES ontology_nodes(id) ON DELETE CASCADE,
  voter text NOT NULL,
  value integer NOT NULL CHECK (value IN (-1, 1)),
  note text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE(node_id, voter));
CREATE INDEX IF NOT EXISTS ontology_votes_node_idx ON ontology_votes(node_id);
