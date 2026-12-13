-- Hard data-quality rules. failed_rule is NULL for rows that may enter the fact table;
-- failing rows go to quarantine_prices (flag, don't delete). First failing rule wins.
select
    *,
    case
        when arrival_date is null then 'unparseable_arrival_date'
        when min_price is null or max_price is null or modal_price is null then 'missing_price'
        when min_price <= 0 or max_price <= 0 or modal_price <= 0 then 'non_positive_price'
        when not (min_price <= modal_price and modal_price <= max_price) then 'min_modal_max_order'
        when arrival_date > ingest_date + interval 1 day then 'arrival_after_ingest'
    end as failed_rule
from {{ ref('int_prices__resolved') }}
