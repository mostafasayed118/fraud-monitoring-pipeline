-- Silver transform mirroring scripts/fraud_pipeline.py transform():
-- deduplicated on the deterministic transaction key, balance columns and
-- is_flagged_fraud never leave Bronze.
select distinct on (source_file_sha256, source_row_number)
    encode(sha256(convert_to(
        'paysim|' || source_file_sha256 || '|' || source_row_number,
        'UTF8')), 'hex') as transaction_key,
    batch_id,
    source_file_sha256 || ':' || source_row_number as source_record_id,
    timestamptz '2027-01-01 00:00:00+00' + (step - 1) * interval '1 hour'
        as event_time,
    step,
    (step - 1) / 24 + 1 as day,
    mod(step - 1, 24) as hour_of_day,
    type as transaction_type,
    amount,
    name_orig as origin_account_id,
    name_dest as destination_account_id,
    is_fraud = 1 as is_fraud_label,
    (step - 1) / 24 + 1 between 1 and 30 as is_in_core_scope
from {{ source('bronze', 'raw_transactions') }}
order by source_file_sha256, source_row_number, batch_id
