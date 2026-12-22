select
    encode(sha256(convert_to(transaction_type, 'UTF8')), 'hex')
        as transaction_type_key,
    transaction_type
from (select distinct transaction_type from {{ ref('stg_transactions') }}) t
