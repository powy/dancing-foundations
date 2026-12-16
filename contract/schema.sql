ALTER TABLE ONLY public.email_outbox
    ADD CONSTRAINT pk_email_outbox PRIMARY KEY (id);

ALTER TABLE ONLY public.project_identity
    ADD CONSTRAINT pk_project_identity PRIMARY KEY (singleton);

CREATE TABLE public.email_outbox (
    id uuid NOT NULL,
    recipient text NOT NULL,
    subject text,
    text_body text,
    html_body text,
    status text DEFAULT 'queued'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    CONSTRAINT ck_email_outbox_final_row_has_no_content CHECK (((status = 'queued'::text) OR ((subject IS NULL) AND (text_body IS NULL) AND (html_body IS NULL)))),
    CONSTRAINT ck_email_outbox_finished_when_final CHECK (((status = 'queued'::text) = (finished_at IS NULL))),
    CONSTRAINT ck_email_outbox_queued_row_has_content CHECK (((status <> 'queued'::text) OR ((subject IS NOT NULL) AND (text_body IS NOT NULL)))),
    CONSTRAINT ck_email_outbox_status_known CHECK ((status = ANY (ARRAY['queued'::text, 'sent'::text, 'failed'::text])))
);

CREATE TABLE public.project_identity (
    singleton boolean DEFAULT true NOT NULL,
    name text NOT NULL,
    CONSTRAINT ck_project_identity_single_row CHECK (singleton)
);

GRANT SELECT ON TABLE public.project_identity TO app_user;

GRANT SELECT,INSERT,UPDATE ON TABLE public.email_outbox TO app_user;

REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_user;
