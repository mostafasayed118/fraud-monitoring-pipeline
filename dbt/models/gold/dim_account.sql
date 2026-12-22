select
    encode(sha256(convert_to(account_id, 'UTF8')), 'hex') as account_key,
    account_id,
    left(account_id, 1) as account_prefix,
    min(step) as first_seen_step,
    max(step) as last_seen_step
from (
    select origin_account_id as account_id, step from {{ ref('stg_transactions') }}
    union all
    select destination_account_id, step from {{ ref('stg_transactions') }}
) a
group by account_id
