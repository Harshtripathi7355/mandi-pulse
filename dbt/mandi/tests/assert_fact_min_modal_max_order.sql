-- Hard rule must hold in the fact table: min_price <= modal_price <= max_price.
select *
from {{ ref('fct_mandi_price_daily') }}
where not (min_price <= modal_price and modal_price <= max_price)
