-- Rows that failed a hard rule. Nothing is deleted: every row stays traceable to its raw file.
select
    * exclude (loaded_at),
    loaded_at as detected_at
from {{ ref('int_prices__validated') }}
where failed_rule is not null
