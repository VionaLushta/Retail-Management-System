BEGIN;
CREATE TABLE public.user_sessions (
    token_digest text PRIMARY KEY CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    user_id bigint NOT NULL REFERENCES public.users(user_id),
    credential_version bigint NOT NULL CHECK (credential_version >= 0),
    started_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > started_at)
);
CREATE INDEX user_sessions_owner ON public.user_sessions(user_id, expires_at) WHERE revoked_at IS NULL;
CREATE TABLE public.security_audit (
    actor_id bigint NOT NULL REFERENCES public.users(user_id),
    action text NOT NULL CHECK (action IN ('login','logout','revoke_other_sessions','role_changed')),
    entity_id bigint NOT NULL REFERENCES public.users(user_id),
    occurred_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    previous_role text,
    new_role text,
    CHECK ((action = 'role_changed') = (previous_role IS NOT NULL AND new_role IS NOT NULL))
);
CREATE INDEX security_audit_recent ON public.security_audit(occurred_at DESC);
REVOKE ALL ON public.user_sessions, public.security_audit FROM PUBLIC;
GRANT SELECT ON public.user_sessions, public.security_audit TO retail_account_writer;
GRANT INSERT (token_digest,user_id,credential_version,expires_at), UPDATE (revoked_at)
    ON public.user_sessions TO retail_account_writer;
GRANT INSERT (actor_id,action,entity_id,previous_role,new_role)
    ON public.security_audit TO retail_account_writer;
COMMIT;
