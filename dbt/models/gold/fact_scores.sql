-- Amount signal only in step 3, eligible types only, frozen thresholds from
-- training days 1-20. Step 4 adds first-seen destination and night modifier.
with thresholds as (
    select * from (values
        ('TRANSFER', 10000000.0),
        ('CASH_OUT', 578907.322)
    ) as v (transaction_type, p99_amount)
)
select
    s.transaction_key,
    'amount_only' as scorer,
    'v1' as scorer_version,
    least(100, 100 * s.amount / t.p99_amount) as score,
    s.amount >= t.p99_amount as signal_amount
from {{ ref('stg_transactions') }} s
join thresholds t on t.transaction_type = s.transaction_type
where s.transaction_type in ('TRANSFER', 'CASH_OUT')
  and s.is_in_core_scope
