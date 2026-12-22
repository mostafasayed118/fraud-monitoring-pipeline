-- Fraud Monitoring step 2 thin slice schema (PostgreSQL)
create schema if not exists bronze;
create schema if not exists silver;
create schema if not exists gold;

create table if not exists bronze.pipeline_batches (
  batch_id text primary key,
  source_system text not null,
  source_file_sha256 text not null,
  step integer not null,
  status text not null,
  rows_received integer not null default 0,
  rows_inserted integer not null default 0,
  rows_rejected integer not null default 0,
  amount_total numeric not null default 0,
  started_at timestamptz not null default now(),
  completed_at timestamptz,
  error_message text
);

create table if not exists bronze.raw_transactions (
  ingest_id text primary key,
  batch_id text not null references bronze.pipeline_batches(batch_id),
  delivery_seq integer not null default 1,
  source_system text not null,
  source_file_sha256 text not null,
  source_row_number bigint not null,
  ingested_at timestamptz not null default now(),
  step integer not null,
  type text not null,
  amount numeric not null,
  name_orig text not null,
  oldbalance_org numeric,
  newbalance_orig numeric,
  name_dest text not null,
  oldbalance_dest numeric,
  newbalance_dest numeric,
  is_fraud integer not null,
  is_flagged_fraud integer not null,
  unique (batch_id, source_row_number, delivery_seq)
);

create table if not exists silver.stg_transactions (
  transaction_key text primary key,
  batch_id text not null,
  source_record_id text not null,
  event_time timestamptz not null,
  processing_time timestamptz not null default now(),
  step integer not null,
  day integer not null,
  hour_of_day integer not null,
  transaction_type text not null,
  amount numeric not null check (amount >= 0),
  origin_account_id text not null,
  destination_account_id text not null,
  is_fraud_label boolean not null,
  is_in_core_scope boolean not null
);

create table if not exists gold.dim_account (
  account_key text primary key,
  account_id text not null unique,
  account_prefix text not null,
  first_seen_step integer,
  last_seen_step integer
);

create table if not exists gold.dim_time (
  date_key text primary key,
  event_time timestamptz not null,
  step integer not null unique,
  day integer not null,
  hour_of_day integer not null,
  is_night boolean not null
);

create table if not exists gold.dim_transaction_type (
  transaction_type_key text primary key,
  transaction_type text not null unique
);

create table if not exists gold.fact_transactions (
  transaction_key text primary key,
  date_key text not null,
  origin_account_key text not null,
  destination_account_key text not null,
  transaction_type_key text not null,
  amount numeric not null,
  is_fraud_label boolean not null,
  is_in_core_scope boolean not null
);

create table if not exists gold.ref_amount_thresholds (
  threshold_version text not null,
  transaction_type text not null,
  p99_amount numeric not null,
  training_period text not null,
  primary key (threshold_version, transaction_type)
);

create table if not exists gold.fact_scores (
  transaction_key text not null,
  scorer text not null,
  scorer_version text not null,
  score numeric not null,
  signal_amount boolean not null,
  scored_at timestamptz not null default now(),
  primary key (transaction_key, scorer, scorer_version)
);

create table if not exists gold.fact_alert_selection (
  evaluation_run_id text not null,
  transaction_key text not null,
  scoring_strategy text not null,
  strategy_version text not null,
  alert_budget integer not null,
  rank_in_day integer not null,
  simulation_day integer not null,
  is_selected boolean not null,
  primary key (evaluation_run_id, transaction_key, scoring_strategy, alert_budget)
);

create table if not exists gold.agg_fraud_daily (
  simulation_day integer not null,
  scoring_strategy text not null,
  alert_budget integer not null,
  transactions integer not null,
  fraud_labels integer not null,
  alerts integer not null,
  alert_precision numeric,
  alert_recall numeric,
  flagged_amount numeric not null,
  fraud_amount_caught numeric not null,
  primary key (simulation_day, scoring_strategy, alert_budget)
);

create table if not exists gold.dq_results (
  run_id text not null,
  batch_id text,
  test_name text not null,
  table_name text not null,
  status text not null,
  failed_rows bigint not null,
  checked_at timestamptz not null default now(),
  details text,
  primary key (run_id, test_name)
);

-- No secondary indexes on the big Bronze/Silver tables: bulk loads and
-- full scans dominate this workload, and index maintenance during COPY
-- and transform inserts cost more than the queries they would speed up.
drop index if exists bronze.idx_bronze_step;
drop index if exists silver.idx_silver_day_type;
create index if not exists idx_selection_day_rank
  on gold.fact_alert_selection (simulation_day, rank_in_day);

-- Bulk rebuild tables: autovacuum during a load competes for the same IO.
-- Truncate/rebuild cycles do not leave dead tuples worth vacuuming mid-run.
alter table bronze.raw_transactions set (autovacuum_enabled = false);
alter table silver.stg_transactions set (autovacuum_enabled = false);
alter table gold.fact_transactions set (autovacuum_enabled = false);
alter table gold.fact_scores set (autovacuum_enabled = false);
alter table gold.dim_account set (autovacuum_enabled = false);

-- Fact-to-dimension relationships are enforced by DQ and dbt relationship
-- tests. Per-row FK probes on 6.3M bulk-loaded rows cost more than they
-- protect in a rebuild-from-Bronze warehouse.
alter table gold.fact_transactions
  drop constraint if exists fact_transactions_date_key_fkey,
  drop constraint if exists fact_transactions_origin_account_key_fkey,
  drop constraint if exists fact_transactions_destination_account_key_fkey,
  drop constraint if exists fact_transactions_transaction_type_key_fkey;

-- Step 4 session A: destination-history features and rule weights.
create table if not exists gold.feat_destination_history (
  transaction_key text primary key,
  destination_prior_rows integer not null,
  destination_prior_amount numeric not null,
  destination_prior_24h_rows integer not null,
  destination_prior_24h_amount numeric not null,
  destination_first_seen boolean not null,
  amount_percentile_by_type_train numeric,
  is_night boolean not null
);
create table if not exists gold.ref_amount_percentile_grid (
  transaction_type text primary key,
  grid numeric[] not null,
  training_period text not null
);
create table if not exists gold.ref_rule_weights (
  rule_set_version text primary key,
  w_amount numeric not null,
  w_first_seen numeric not null,
  w_night_modifier numeric not null,
  tuned_on text not null,
  grid_description text not null
);
alter table gold.fact_scores
  add column if not exists signal_first_seen boolean not null default false,
  add column if not exists signal_night_modifier boolean not null default false;
alter table gold.agg_fraud_daily
  add column if not exists strategy_version text not null default 'v1';
alter table gold.feat_destination_history set (autovacuum_enabled = false);
create table if not exists gold.ref_amount_percentile_points (
  transaction_type text not null,
  percentile numeric not null,
  threshold_amount numeric not null,
  training_period text not null,
  primary key (transaction_type, percentile)
);
create index if not exists idx_percentile_points_lookup
  on gold.ref_amount_percentile_points (transaction_type, threshold_amount);
