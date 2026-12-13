-- Every staged row must end up either in the fact (possibly as a deduplicated copy) or in
-- quarantine. Lost rows would mean a silent bug in the pipeline.
with staged as (select count(*) as n from {{ ref('stg_agmarknet__prices') }}),

passed as (select count(*) as n from {{ ref('int_prices__validated') }}
where failed_rule is null
),

quarantined as (select count(*) as n from {{ ref('quarantine_prices') }})

select *
from staged, passed, quarantined
where staged.n <> passed.n + quarantined.n
