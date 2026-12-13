{{ config(severity='warn') }}
-- Soft rule (warn): modal price > anomaly_ratio x off its trailing 30-day median. These rows
-- stay in the fact table with dq_flags set; a warning makes them visible on every build.
select price_key, arrival_date, market_id_canonical, modal_price, trailing_30d_median
from {{ ref('fct_mandi_price_daily') }}
where is_price_anomaly
