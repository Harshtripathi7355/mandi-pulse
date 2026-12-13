{#- Use the custom schema name as-is (staging, marts, ...) instead of <target>_<custom>. -#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}{{ target.schema }}{%- else -%}{{ custom_schema_name | trim }}{%- endif -%}
{%- endmacro %}

{#- Great-circle distance in km between two lat/lon points (degrees). -#}
{% macro haversine_km(lat1, lon1, lat2, lon2) -%}
    (2 * 6371.0088 * asin(sqrt(
        pow(sin(radians(({{ lat2 }}) - ({{ lat1 }})) / 2), 2)
        + cos(radians({{ lat1 }})) * cos(radians({{ lat2 }}))
        * pow(sin(radians(({{ lon2 }}) - ({{ lon1 }})) / 2), 2)
    )))
{%- endmacro %}

{#- Trim, collapse internal whitespace, empty string -> NULL. -#}
{% macro clean_text(col) -%}
    nullif(trim(regexp_replace({{ col }}, '\s+', ' ', 'g')), '')
{%- endmacro %}

{#- Upper-cased key used for joins and grouping (case- and whitespace-insensitive). -#}
{% macro text_key(col) -%}
    upper({{ clean_text(col) }})
{%- endmacro %}

{#- Parse an Agmarknet date string: dd/mm/yyyy, yyyy-mm-dd, dd-mm-yyyy, dd/mm/yy. -#}
{% macro parse_agmark_date(col) -%}
    coalesce(
        try_strptime({{ col }}, '%d/%m/%Y'),
        try_strptime({{ col }}, '%Y-%m-%d'),
        try_strptime({{ col }}, '%d-%m-%Y'),
        try_strptime({{ col }}, '%d/%m/%y')
    )::date
{%- endmacro %}

{#- Price text -> double (strips thousands separators and spaces). -#}
{% macro parse_price(col) -%}
    try_cast(nullif(replace(replace(trim({{ col }}), ',', ''), ' ', ''), '') as double)
{%- endmacro %}

{#- Slug used in durable ids; mirrors entity_resolution.normalize.slug. -#}
{% macro slug(col) -%}
    trim(regexp_replace(lower(strip_accents(coalesce({{ col }}, ''))), '[^a-z0-9]+', '-', 'g'), '-')
{%- endmacro %}

{#- Durable market id <state>__<district>__<market>; mirrors entity_resolution.normalize.market_id. -#}
{% macro market_id(state, district, market) -%}
    {{ slug(state) }} || '__' || {{ slug(district) }} || '__' || {{ slug(market) }}
{%- endmacro %}
