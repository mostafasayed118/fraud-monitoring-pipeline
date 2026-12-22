select * from {{ ref('stg_transactions') }} where step < 1 or step > 743
