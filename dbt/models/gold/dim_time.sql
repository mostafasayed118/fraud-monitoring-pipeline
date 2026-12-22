select
    'step-' || step as date_key,
    min(event_time) as event_time,
    step,
    min(day) as day,
    min(hour_of_day) as hour_of_day,
    min(hour_of_day) between 0 and 7 as is_night
from {{ ref('stg_transactions') }}
group by step
