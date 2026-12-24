"""Transaction-local actor context for database profile activity triggers."""


def set_activity_actor(db, actor):
    """Attach an authenticated actor to trigger-written audit events."""
    if not actor or not isinstance(actor.get('user_id'), int) or not actor.get('role'):
        raise ValueError('An authenticated activity actor is required.')
    db.execute("""SELECT set_config('retail.activity_actor_id',%s,true),
        set_config('retail.activity_actor_role',%s,true)""",
        (str(actor['user_id']), actor['role']))
