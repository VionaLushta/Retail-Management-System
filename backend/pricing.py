"""Catalog pricing shared by public catalog, quotes, and order placement."""
PROMOTION_KIND = "(to_jsonb(products)->>'promotion_kind')"
PROMOTION_VALUE = "(to_jsonb(products)->>'promotion_value')::numeric"
PROMOTION_START = "(to_jsonb(products)->>'promotion_starts_at')::timestamptz"
PROMOTION_END = "(to_jsonb(products)->>'promotion_ends_at')::timestamptz"
PROMOTION_ACTIVE = (
    f"{PROMOTION_KIND} IS NOT NULL AND coalesce((to_jsonb(products)->'catalog_metadata'->>'promotion_enabled')::boolean,true) AND ({PROMOTION_START} IS NULL OR {PROMOTION_START}<=statement_timestamp())"
    f" AND ({PROMOTION_END} IS NULL OR {PROMOTION_END}>statement_timestamp())"
)
METADATA = "(to_jsonb(products)->'catalog_metadata')"
SCHEDULE_AT = f"({METADATA}->>'price_starts_at')::timestamptz"
SCHEDULE_PRICE = f"({METADATA}->>'scheduled_price')::numeric"
REGULAR_PRICE = f"CASE WHEN {SCHEDULE_AT}<=statement_timestamp() THEN {SCHEDULE_PRICE} ELSE unit_price END"
EFFECTIVE_PRICE = (
    f"CASE WHEN {PROMOTION_ACTIVE} THEN greatest(0.01, CASE {PROMOTION_KIND}"
    f" WHEN 'percent' THEN round(({REGULAR_PRICE})*(100-{PROMOTION_VALUE})/100,2)"
    f" WHEN 'fixed' THEN ({REGULAR_PRICE})-{PROMOTION_VALUE} ELSE {PROMOTION_VALUE} END)"
    f" ELSE ({REGULAR_PRICE}) END"
)
PROMOTION_PROJECTION = (
    f"({REGULAR_PRICE}) AS regular_price, "
    f"CASE WHEN {PROMOTION_ACTIVE} THEN {PROMOTION_END} END AS sale_ends_at"
)


def audit_context(db, actor, reason):
    db.execute("""SELECT set_config('retail.product_actor',%s,true),
        set_config('retail.product_reason',%s,true),
        set_config('retail.activity_actor_id',%s,true),
        set_config('retail.activity_actor_role',coalesce((SELECT role FROM public.users WHERE user_id=%s),''),true)""",
        (str(actor), reason, str(actor), actor))
