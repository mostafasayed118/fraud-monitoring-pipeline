select fs.*
from {{ ref('fact_scores') }} fs
join {{ ref('stg_transactions') }} s using (transaction_key)
where s.transaction_type not in ('TRANSFER', 'CASH_OUT')
   or not s.is_in_core_scope
