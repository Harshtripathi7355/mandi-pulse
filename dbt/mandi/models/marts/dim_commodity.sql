select distinct
    md5(concat_ws('|', commodity_canonical, upper(variety), upper(grade))) as commodity_sk,
    commodity_canonical,
    commodity_group,
    variety,
    grade,
    'Rs/quintal'  as unit,
    is_msp_crop,
    msp_crop_key
from {{ ref('int_prices__deduped') }}
qualify row_number() over (
    partition by commodity_canonical, upper(variety), upper(grade) order by variety, grade
) = 1
