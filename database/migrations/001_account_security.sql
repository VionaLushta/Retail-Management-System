-- Operator-reviewed migration. Never run with the API readonly role or at startup.
-- Apply to the approved existing Neon branch after backup/review.
BEGIN;
ALTER TABLE public.users ADD COLUMN credential_version bigint NOT NULL DEFAULT 0
    CHECK (credential_version >= 0);
CREATE TABLE public.password_reset_tokens (
    token_hash varchar(64) PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    user_id bigint NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    credential_version bigint NOT NULL CHECK (credential_version >= 0),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > created_at),
    consumed_at timestamptz
);
CREATE INDEX password_reset_tokens_user_idx ON public.password_reset_tokens(user_id);
REVOKE ALL ON public.password_reset_tokens FROM PUBLIC;
COMMIT;
