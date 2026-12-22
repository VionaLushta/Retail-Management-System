BEGIN;
CREATE TABLE public.communication_threads (
    id uuid PRIMARY KEY,
    creator_id bigint NOT NULL REFERENCES public.users(user_id),
    recipient_id bigint NOT NULL REFERENCES public.users(user_id),
    kind text NOT NULL CHECK (kind IN ('internal','support')),
    subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 120),
    order_id bigint REFERENCES public.customer_orders(order_id),
    creator_archived boolean NOT NULL DEFAULT false,
    recipient_archived boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (creator_id <> recipient_id)
);
CREATE INDEX communication_threads_creator ON public.communication_threads(creator_id, created_at DESC);
CREATE INDEX communication_threads_recipient ON public.communication_threads(recipient_id, created_at DESC);
CREATE TABLE public.communication_messages (
    id uuid PRIMARY KEY,
    thread_id uuid NOT NULL REFERENCES public.communication_threads(id),
    sender_id bigint NOT NULL REFERENCES public.users(user_id),
    body text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
    reply_to uuid,
    attachment_type text CHECK (attachment_type IN ('image/png','image/jpeg','application/pdf')),
    attachment_data bytea CHECK (octet_length(attachment_data) BETWEEN 1 AND 1048576),
    CHECK ((attachment_type IS NULL) = (attachment_data IS NULL)),
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    UNIQUE (thread_id,id),
    FOREIGN KEY (thread_id,reply_to) REFERENCES public.communication_messages(thread_id,id)
);
CREATE INDEX communication_messages_thread ON public.communication_messages(thread_id, created_at DESC, id DESC);
CREATE TABLE public.communication_notifications (
    recipient_id bigint NOT NULL REFERENCES public.users(user_id),
    event_key text NOT NULL,
    recipient_role text NOT NULL,
    category text NOT NULL CHECK (category IN ('message','support','order','delivery','payment')),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    thread_id uuid REFERENCES public.communication_threads(id),
    order_id bigint REFERENCES public.customer_orders(order_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    PRIMARY KEY (recipient_id,event_key)
);
CREATE INDEX communication_notifications_history ON public.communication_notifications(recipient_id, created_at DESC, event_key);
REVOKE ALL ON public.communication_threads, public.communication_messages, public.communication_notifications FROM PUBLIC;
GRANT SELECT ON public.communication_threads, public.communication_messages, public.communication_notifications TO retail_account_writer;
GRANT INSERT (id,creator_id,recipient_id,kind,subject,order_id), UPDATE (creator_archived,recipient_archived)
    ON public.communication_threads TO retail_account_writer;
GRANT INSERT (id,thread_id,sender_id,body,reply_to,attachment_type,attachment_data), UPDATE (read_at) ON public.communication_messages TO retail_account_writer;
GRANT INSERT (recipient_id,event_key,recipient_role,category,title,thread_id,order_id), UPDATE (read_at)
    ON public.communication_notifications TO retail_account_writer;
COMMIT;
