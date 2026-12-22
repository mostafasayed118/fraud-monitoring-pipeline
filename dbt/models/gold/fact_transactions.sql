select
    s.transaction_key,
    'step-' || s.step as date_key,
    o.account_key as origin_account_key,
    d.account_key as destination_account_key,
    t.transaction_type_key,
    s.amount,
    s.is_fraud_label,
    s.is_in_core_scope
from {{ ref('stg_transactions') }} s
join {{ ref('dim_account') }} o on o.account_id = s.origin_account_id
join {{ ref('dim_account') }} d on d.account_id = s.destination_account_id
join {{ ref('dim_transaction_type') }} t
  on t.transaction_type = s.transaction_type
