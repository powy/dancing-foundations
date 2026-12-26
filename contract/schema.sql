ALTER TABLE ONLY public.account_settings
    ADD CONSTRAINT fk_account_settings_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.account_settings
    ADD CONSTRAINT pk_account_settings PRIMARY KEY (account_id);

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT pk_accounts PRIMARY KEY (id);

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT uq_accounts_email UNIQUE (email);

ALTER TABLE ONLY public.audit_events
    ADD CONSTRAINT pk_audit_events PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_events
    ADD CONSTRAINT pk_auth_events PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_factors
    ADD CONSTRAINT fk_auth_factors_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.auth_factors
    ADD CONSTRAINT pk_auth_factors PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_tokens
    ADD CONSTRAINT fk_auth_tokens_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.auth_tokens
    ADD CONSTRAINT pk_auth_tokens PRIMARY KEY (id);

ALTER TABLE ONLY public.auth_tokens
    ADD CONSTRAINT uq_auth_tokens_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.credentials
    ADD CONSTRAINT fk_credentials_sign_in_method_id_sign_in_methods FOREIGN KEY (sign_in_method_id) REFERENCES public.sign_in_methods(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.credentials
    ADD CONSTRAINT pk_credentials PRIMARY KEY (sign_in_method_id);

ALTER TABLE ONLY public.email_deliverability
    ADD CONSTRAINT fk_email_deliverability_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.email_deliverability
    ADD CONSTRAINT pk_email_deliverability PRIMARY KEY (account_id);

ALTER TABLE ONLY public.email_outbox
    ADD CONSTRAINT pk_email_outbox PRIMARY KEY (id);

ALTER TABLE ONLY public.files
    ADD CONSTRAINT fk_files_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.files
    ADD CONSTRAINT fk_files_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id);

ALTER TABLE ONLY public.files
    ADD CONSTRAINT pk_files PRIMARY KEY (id);

ALTER TABLE ONLY public.files
    ADD CONSTRAINT uq_files_organization_id_id UNIQUE (organization_id, id);

ALTER TABLE ONLY public.files
    ADD CONSTRAINT uq_files_storage_key UNIQUE (storage_key);

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT fk_idempotency_keys_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT pk_idempotency_keys PRIMARY KEY (account_id, key);

ALTER TABLE ONLY public.invitations
    ADD CONSTRAINT fk_invitations_invited_by_accounts FOREIGN KEY (invited_by) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.invitations
    ADD CONSTRAINT fk_invitations_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id);

ALTER TABLE ONLY public.invitations
    ADD CONSTRAINT pk_invitations PRIMARY KEY (id);

ALTER TABLE ONLY public.invitations
    ADD CONSTRAINT uq_invitations_organization_id_id UNIQUE (organization_id, id);

ALTER TABLE ONLY public.invitations
    ADD CONSTRAINT uq_invitations_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT fk_item_attachments_created_by_accounts FOREIGN KEY (created_by) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT fk_item_attachments_organization_id_file_id_files FOREIGN KEY (organization_id, file_id) REFERENCES public.files(organization_id, id);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT fk_item_attachments_organization_id_item_id_items FOREIGN KEY (organization_id, item_id) REFERENCES public.items(organization_id, id);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT fk_item_attachments_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT pk_item_attachments PRIMARY KEY (id);

ALTER TABLE ONLY public.item_attachments
    ADD CONSTRAINT uq_item_attachments_organization_id_file_id UNIQUE (organization_id, file_id);

ALTER TABLE ONLY public.items
    ADD CONSTRAINT fk_items_created_by_accounts FOREIGN KEY (created_by) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.items
    ADD CONSTRAINT fk_items_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id);

ALTER TABLE ONLY public.items
    ADD CONSTRAINT pk_items PRIMARY KEY (id);

ALTER TABLE ONLY public.items
    ADD CONSTRAINT uq_items_organization_id_id UNIQUE (organization_id, id);

ALTER TABLE ONLY public.memberships
    ADD CONSTRAINT fk_memberships_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.memberships
    ADD CONSTRAINT fk_memberships_organization_id_organizations FOREIGN KEY (organization_id) REFERENCES public.organizations(id);

ALTER TABLE ONLY public.memberships
    ADD CONSTRAINT pk_memberships PRIMARY KEY (id);

ALTER TABLE ONLY public.memberships
    ADD CONSTRAINT uq_memberships_organization_id_account_id UNIQUE (organization_id, account_id);

ALTER TABLE ONLY public.memberships
    ADD CONSTRAINT uq_memberships_organization_id_id UNIQUE (organization_id, id);

ALTER TABLE ONLY public.oidc_exchanges
    ADD CONSTRAINT fk_oidc_exchanges_session_id_sessions FOREIGN KEY (session_id) REFERENCES public.sessions(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.oidc_exchanges
    ADD CONSTRAINT pk_oidc_exchanges PRIMARY KEY (state_hash);

ALTER TABLE ONLY public.operator_credentials
    ADD CONSTRAINT fk_operator_credentials_operator_id_operators FOREIGN KEY (operator_id) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operator_credentials
    ADD CONSTRAINT pk_operator_credentials PRIMARY KEY (operator_id);

ALTER TABLE ONLY public.operator_factors
    ADD CONSTRAINT fk_operator_factors_operator_id_operators FOREIGN KEY (operator_id) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operator_factors
    ADD CONSTRAINT pk_operator_factors PRIMARY KEY (id);

ALTER TABLE ONLY public.operator_invitations
    ADD CONSTRAINT fk_operator_invitations_operator_id_operators FOREIGN KEY (operator_id) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operator_invitations
    ADD CONSTRAINT pk_operator_invitations PRIMARY KEY (id);

ALTER TABLE ONLY public.operator_invitations
    ADD CONSTRAINT uq_operator_invitations_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.operator_pending_sign_ins
    ADD CONSTRAINT fk_operator_pending_sign_ins_operator_id_operators FOREIGN KEY (operator_id) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operator_pending_sign_ins
    ADD CONSTRAINT pk_operator_pending_sign_ins PRIMARY KEY (id);

ALTER TABLE ONLY public.operator_pending_sign_ins
    ADD CONSTRAINT uq_operator_pending_sign_ins_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.operator_sessions
    ADD CONSTRAINT fk_operator_sessions_operator_id_operators FOREIGN KEY (operator_id) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operator_sessions
    ADD CONSTRAINT pk_operator_sessions PRIMARY KEY (id);

ALTER TABLE ONLY public.operator_sessions
    ADD CONSTRAINT uq_operator_sessions_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.operators
    ADD CONSTRAINT fk_operators_invited_by_operators FOREIGN KEY (invited_by) REFERENCES public.operators(id);

ALTER TABLE ONLY public.operators
    ADD CONSTRAINT pk_operators PRIMARY KEY (id);

ALTER TABLE ONLY public.operators
    ADD CONSTRAINT uq_operators_email UNIQUE (email);

ALTER TABLE ONLY public.organizations
    ADD CONSTRAINT fk_organizations_personal_account_id_accounts FOREIGN KEY (personal_account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.organizations
    ADD CONSTRAINT pk_organizations PRIMARY KEY (id);

ALTER TABLE ONLY public.organizations
    ADD CONSTRAINT uq_organizations_personal_account_id UNIQUE (personal_account_id);

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT fk_profiles_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT pk_profiles PRIMARY KEY (account_id);

ALTER TABLE ONLY public.project_identity
    ADD CONSTRAINT pk_project_identity PRIMARY KEY (singleton);

ALTER TABLE ONLY public.rate_limit_counters
    ADD CONSTRAINT pk_rate_limit_counters PRIMARY KEY (key, window_start);

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT fk_sessions_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT pk_sessions PRIMARY KEY (id);

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT uq_sessions_token_hash UNIQUE (token_hash);

ALTER TABLE ONLY public.sign_in_methods
    ADD CONSTRAINT fk_sign_in_methods_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.sign_in_methods
    ADD CONSTRAINT pk_sign_in_methods PRIMARY KEY (id);

ALTER TABLE ONLY public.sign_in_methods
    ADD CONSTRAINT uq_sign_in_methods_issuer_subject UNIQUE (issuer, subject);

ALTER TABLE ONLY public.terms_acceptances
    ADD CONSTRAINT fk_terms_acceptances_account_id_accounts FOREIGN KEY (account_id) REFERENCES public.accounts(id);

ALTER TABLE ONLY public.terms_acceptances
    ADD CONSTRAINT pk_terms_acceptances PRIMARY KEY (account_id, version);

ALTER TABLE ONLY public.webhook_events
    ADD CONSTRAINT pk_webhook_events PRIMARY KEY (id);

ALTER TABLE ONLY public.webhook_events
    ADD CONSTRAINT uq_webhook_events_provider_delivery_id UNIQUE (provider, delivery_id);

CREATE FUNCTION public.audit_events_set_recorded_at() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
BEGIN
    NEW.recorded_at := now();
    RETURN NEW;
END
$$;

CREATE FUNCTION public.auth_events_set_recorded_at() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
BEGIN
    NEW.recorded_at := now();
    RETURN NEW;
END
$$;

CREATE FUNCTION public.files_keep_published_description() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id
        OR NEW.purpose IS DISTINCT FROM OLD.purpose
        OR NEW.account_id IS DISTINCT FROM OLD.account_id
        OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
        OR NEW.display_name IS DISTINCT FROM OLD.display_name
        OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'a file keeps its identity, owner, key and name'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- An attachment stays in its organization; an account file may move to the account's new
    -- personal organization, its key not containing the organization (ADR-0055).
    IF NEW.organization_id IS DISTINCT FROM OLD.organization_id AND OLD.account_id IS NULL THEN
        RAISE EXCEPTION 'a file keeps its identity, owner, key and name'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF NOT ((OLD.state = 'pending' AND NEW.state IN ('pending', 'ready', 'deleting'))
        OR (OLD.state = 'ready' AND NEW.state IN ('ready', 'deleting'))
        OR (OLD.state = 'deleting' AND NEW.state = 'deleting')) THEN
        RAISE EXCEPTION 'a file moves forward: pending, ready, deleting'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF OLD.state <> 'pending' AND (
        NEW.size_bytes IS DISTINCT FROM OLD.size_bytes
        OR NEW.detected_type IS DISTINCT FROM OLD.detected_type
        OR (OLD.content_hash IS NOT NULL AND NEW.content_hash IS DISTINCT FROM OLD.content_hash)
    ) THEN
        RAISE EXCEPTION 'what a published file says of its content does not change'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION public.purge_audit_events(batch_size integer) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    SET "TimeZone" TO 'UTC'
    AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT id FROM public.audit_events
        WHERE recorded_at < now() - interval '12 months'
        ORDER BY recorded_at
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.audit_events AS e USING doomed AS d WHERE e.id = d.id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$;

CREATE FUNCTION public.purge_auth_events(batch_size integer) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    SET "TimeZone" TO 'UTC'
    AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT id FROM public.auth_events
        WHERE recorded_at < now() - interval '12 months'
        ORDER BY recorded_at
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.auth_events AS e USING doomed AS d WHERE e.id = d.id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$;

CREATE FUNCTION public.purge_email_outbox(batch_size integer, retention_days integer) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT id FROM public.email_outbox
        WHERE status IN ('sent', 'failed')
          AND finished_at < clock_timestamp() - make_interval(days => greatest(retention_days, 1))
        ORDER BY finished_at
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.email_outbox AS e USING doomed AS d WHERE e.id = d.id;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$;

CREATE FUNCTION public.purge_rate_limit_counters(batch_size integer) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    SET "TimeZone" TO 'UTC'
    AS $$
DECLARE
    removed integer;
BEGIN
    WITH doomed AS (
        SELECT key, window_start FROM public.rate_limit_counters
        WHERE window_end < clock_timestamp() - interval '24 hours'
        ORDER BY window_end
        LIMIT least(greatest(batch_size, 1), 10000)
    )
    DELETE FROM public.rate_limit_counters AS c USING doomed AS d
    WHERE c.key = d.key AND c.window_start = d.window_start;
    GET DIAGNOSTICS removed = ROW_COUNT;
    RETURN removed;
END
$$;

CREATE INDEX ix_audit_events_organization_id_occurred_at_id ON public.audit_events USING btree (organization_id, occurred_at, id);

CREATE INDEX ix_audit_events_recorded_at ON public.audit_events USING btree (recorded_at);

CREATE INDEX ix_auth_events_recorded_at ON public.auth_events USING btree (recorded_at);

CREATE INDEX ix_auth_factors_account_id ON public.auth_factors USING btree (account_id);

CREATE INDEX ix_auth_tokens_account_id ON public.auth_tokens USING btree (account_id);

CREATE INDEX ix_files_account_id ON public.files USING btree (account_id);

CREATE INDEX ix_files_state_created_at ON public.files USING btree (state, created_at);

CREATE INDEX ix_idempotency_keys_created_at ON public.idempotency_keys USING btree (created_at);

CREATE INDEX ix_invitations_invited_by ON public.invitations USING btree (invited_by);

CREATE INDEX ix_item_attachments_created_by ON public.item_attachments USING btree (created_by);

CREATE INDEX ix_item_attachments_organization_id_item_id_created_at_id ON public.item_attachments USING btree (organization_id, item_id, created_at, id);

CREATE INDEX ix_items_created_by ON public.items USING btree (created_by);

CREATE INDEX ix_items_organization_id_created_at_id ON public.items USING btree (organization_id, created_at, id);

CREATE INDEX ix_items_organization_id_title_created_at_id ON public.items USING btree (organization_id, title, created_at DESC, id DESC);

CREATE INDEX ix_memberships_account_id ON public.memberships USING btree (account_id);

CREATE INDEX ix_oidc_exchanges_expires_at ON public.oidc_exchanges USING btree (expires_at);

CREATE INDEX ix_oidc_exchanges_session_id ON public.oidc_exchanges USING btree (session_id);

CREATE INDEX ix_operator_factors_operator_id ON public.operator_factors USING btree (operator_id);

CREATE INDEX ix_operator_pending_sign_ins_operator_id ON public.operator_pending_sign_ins USING btree (operator_id);

CREATE INDEX ix_operator_sessions_operator_id ON public.operator_sessions USING btree (operator_id);

CREATE INDEX ix_rate_limit_counters_window_end ON public.rate_limit_counters USING btree (window_end);

CREATE INDEX ix_sessions_account_id ON public.sessions USING btree (account_id);

CREATE INDEX ix_sign_in_methods_account_id ON public.sign_in_methods USING btree (account_id);

CREATE TABLE public.account_settings (
    account_id uuid NOT NULL,
    version bigint NOT NULL,
    document jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_account_settings_document_is_an_object CHECK ((jsonb_typeof(document) = 'object'::text)),
    CONSTRAINT ck_account_settings_version_positive CHECK ((version >= 1))
);

CREATE TABLE public.accounts (
    id uuid NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    email text NOT NULL,
    email_verified_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    last_active_at timestamp with time zone,
    inactivity_warned_at timestamp with time zone,
    CONSTRAINT ck_accounts_email_is_at_most_254_bytes CHECK ((octet_length(email) <= 254)),
    CONSTRAINT ck_accounts_email_is_normalized CHECK (((email = lower(btrim(email))) AND (POSITION(('@'::text) IN (email)) > 1))),
    CONSTRAINT ck_accounts_status_known CHECK ((status = ANY (ARRAY['active'::text, 'blocked'::text, 'being_deleted'::text])))
);

CREATE TABLE public.audit_events (
    id uuid NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    actor_type text NOT NULL,
    actor_id uuid,
    organization_id uuid,
    action text NOT NULL,
    target_type text,
    target_id uuid,
    operation_id uuid,
    details jsonb DEFAULT '{}'::jsonb NOT NULL,
    request_id text,
    trace_id text,
    CONSTRAINT ck_audit_events_actor_type_known CHECK ((actor_type = ANY (ARRAY['account'::text, 'operator'::text, 'system'::text]))),
    CONSTRAINT ck_audit_events_details_is_object CHECK ((jsonb_typeof(details) = 'object'::text))
);

CREATE TABLE public.auth_events (
    id uuid NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    actor_type text NOT NULL,
    actor_id uuid,
    action text NOT NULL,
    target_type text,
    target_id uuid,
    operation_id uuid,
    details jsonb DEFAULT '{}'::jsonb NOT NULL,
    request_id text,
    trace_id text,
    CONSTRAINT ck_auth_events_actor_type_known CHECK ((actor_type = ANY (ARRAY['account'::text, 'system'::text]))),
    CONSTRAINT ck_auth_events_details_is_object CHECK ((jsonb_typeof(details) = 'object'::text))
);

CREATE TABLE public.auth_factors (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    type text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.auth_tokens (
    id uuid NOT NULL,
    purpose text NOT NULL,
    token_hash bytea NOT NULL,
    account_id uuid,
    email text NOT NULL,
    language text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    consumed_at timestamp with time zone,
    issuer text,
    subject text,
    browser_hash bytea,
    CONSTRAINT ck_auth_tokens_account_unless_sign_up CHECK (((purpose = ANY (ARRAY['sign_up'::text, 'oidc_sign_up'::text])) = (account_id IS NULL))),
    CONSTRAINT ck_auth_tokens_browser_hash_is_32_bytes CHECK (((browser_hash IS NULL) OR (octet_length(browser_hash) = 32))),
    CONSTRAINT ck_auth_tokens_email_is_normalized CHECK (((email = lower(btrim(email))) AND (POSITION(('@'::text) IN (email)) > 1) AND (octet_length(email) <= 254))),
    CONSTRAINT ck_auth_tokens_hash_is_32_bytes CHECK ((octet_length(token_hash) = 32)),
    CONSTRAINT ck_auth_tokens_provider_matches_purpose CHECK ((((purpose = 'oidc_sign_up'::text) = ((issuer IS NOT NULL) AND (subject IS NOT NULL) AND (browser_hash IS NOT NULL))) AND ((issuer IS NULL) = (subject IS NULL)) AND ((issuer IS NULL) = (browser_hash IS NULL)))),
    CONSTRAINT ck_auth_tokens_purpose_known CHECK ((purpose = ANY (ARRAY['sign_up'::text, 'oidc_sign_up'::text, 'email_change'::text, 'password_reset'::text, 'reauthentication_code'::text])))
);

CREATE TABLE public.credentials (
    sign_in_method_id uuid NOT NULL,
    password_hash text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_credentials_hash_is_argon2id CHECK ((password_hash ~~ '$argon2id$%'::text))
);

CREATE TABLE public.email_deliverability (
    account_id uuid NOT NULL,
    address text NOT NULL,
    reason text NOT NULL,
    marked_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_email_deliverability_reason_known CHECK ((reason = ANY (ARRAY['bounced'::text, 'complained'::text, 'suppressed'::text])))
);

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

CREATE TABLE public.files (
    id uuid NOT NULL,
    organization_id uuid NOT NULL,
    purpose text NOT NULL,
    account_id uuid,
    storage_key text NOT NULL,
    display_name text NOT NULL,
    detected_type text,
    size_bytes bigint,
    content_hash text,
    state text DEFAULT 'pending'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    upload_policy text,
    upload_started_at timestamp with time zone,
    announced_size_bytes bigint,
    CONSTRAINT ck_files_announced_size_not_negative CHECK (((announced_size_bytes IS NULL) OR (announced_size_bytes >= 0))),
    CONSTRAINT ck_files_content_hash_sha256_hex CHECK (((content_hash IS NULL) OR (content_hash ~ '^[0-9a-f]{64}$'::text))),
    CONSTRAINT ck_files_display_name_length CHECK (((char_length(display_name) >= 1) AND (char_length(display_name) <= 255))),
    CONSTRAINT ck_files_pending_has_no_content CHECK (((state <> 'pending'::text) OR ((size_bytes IS NULL) AND (detected_type IS NULL) AND (content_hash IS NULL)))),
    CONSTRAINT ck_files_purpose_account CHECK (((purpose = 'attachment'::text) = (account_id IS NULL))),
    CONSTRAINT ck_files_purpose_format CHECK ((purpose ~ '^[a-z][a-z_]*$'::text)),
    CONSTRAINT ck_files_ready_has_size_and_type CHECK (((state <> 'ready'::text) OR ((size_bytes IS NOT NULL) AND (detected_type IS NOT NULL)))),
    CONSTRAINT ck_files_size_not_negative CHECK (((size_bytes IS NULL) OR (size_bytes >= 0))),
    CONSTRAINT ck_files_state_known CHECK ((state = ANY (ARRAY['pending'::text, 'ready'::text, 'deleting'::text]))),
    CONSTRAINT ck_files_storage_key_from_owner CHECK ((((account_id IS NULL) AND (storage_key = ((('org/'::text || (organization_id)::text) || '/'::text) || (id)::text))) OR ((account_id IS NOT NULL) AND (storage_key = ((('account/'::text || (account_id)::text) || '/'::text) || (id)::text))))),
    CONSTRAINT ck_files_upload_policy_format CHECK (((upload_policy IS NULL) OR (upload_policy ~ '^[a-z][a-z_]*$'::text)))
);

CREATE TABLE public.idempotency_keys (
    account_id uuid NOT NULL,
    key uuid NOT NULL,
    fingerprint text NOT NULL,
    state text NOT NULL,
    response_status bigint,
    response_body jsonb,
    response_headers jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_idempotency_keys_fingerprint_is_sha256_hex CHECK ((char_length(fingerprint) = 64)),
    CONSTRAINT ck_idempotency_keys_response_when_complete CHECK ((((state = 'complete'::text) AND (response_status IS NOT NULL) AND (response_body IS NOT NULL) AND (response_headers IS NOT NULL)) OR ((state = 'in_progress'::text) AND (response_status IS NULL) AND (response_body IS NULL) AND (response_headers IS NULL)))),
    CONSTRAINT ck_idempotency_keys_state_known CHECK ((state = ANY (ARRAY['in_progress'::text, 'complete'::text])))
);

CREATE TABLE public.invitations (
    id uuid NOT NULL,
    organization_id uuid NOT NULL,
    email text NOT NULL,
    role text NOT NULL,
    token_hash bytea NOT NULL,
    invited_by uuid NOT NULL,
    language text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    accepted_at timestamp with time zone,
    revoked_at timestamp with time zone,
    CONSTRAINT ck_invitations_accepted_or_revoked_not_both CHECK (((accepted_at IS NULL) OR (revoked_at IS NULL))),
    CONSTRAINT ck_invitations_role_is_known CHECK ((role = ANY (ARRAY['owner'::text, 'admin'::text, 'member'::text]))),
    CONSTRAINT ck_invitations_token_hash_is_a_sha256 CHECK ((length(token_hash) = 32))
);

CREATE TABLE public.item_attachments (
    id uuid NOT NULL,
    organization_id uuid NOT NULL,
    item_id uuid NOT NULL,
    file_id uuid NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.items (
    id uuid NOT NULL,
    organization_id uuid NOT NULL,
    created_by uuid NOT NULL,
    title text NOT NULL,
    description text,
    version bigint DEFAULT '1'::bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_items_description_length CHECK (((description IS NULL) OR (char_length(description) <= 5000))),
    CONSTRAINT ck_items_title_length CHECK (((char_length(title) >= 1) AND (char_length(title) <= 200))),
    CONSTRAINT ck_items_version_positive CHECK ((version >= 1))
);

CREATE TABLE public.memberships (
    id uuid NOT NULL,
    organization_id uuid NOT NULL,
    account_id uuid NOT NULL,
    role text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_memberships_role_is_known CHECK ((role = ANY (ARRAY['owner'::text, 'admin'::text, 'member'::text])))
);

CREATE TABLE public.oidc_exchanges (
    state_hash bytea NOT NULL,
    purpose text NOT NULL,
    nonce text NOT NULL,
    code_verifier text NOT NULL,
    browser_hash bytea NOT NULL,
    session_id uuid,
    created_at timestamp with time zone NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    consumed_at timestamp with time zone,
    CONSTRAINT ck_oidc_exchanges_browser_hash_is_32_bytes CHECK ((octet_length(browser_hash) = 32)),
    CONSTRAINT ck_oidc_exchanges_expiry_after_creation CHECK ((expires_at > created_at)),
    CONSTRAINT ck_oidc_exchanges_purpose_known CHECK ((purpose = ANY (ARRAY['sign_in'::text, 'reauthenticate'::text, 'link'::text]))),
    CONSTRAINT ck_oidc_exchanges_session_matches_purpose CHECK (((purpose = ANY (ARRAY['reauthenticate'::text, 'link'::text])) = (session_id IS NOT NULL))),
    CONSTRAINT ck_oidc_exchanges_state_hash_is_32_bytes CHECK ((octet_length(state_hash) = 32))
);

CREATE TABLE public.operator_credentials (
    operator_id uuid NOT NULL,
    password_hash text NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_operator_credentials_hash_is_argon2id CHECK ((password_hash ~~ '$argon2id$%'::text))
);

CREATE TABLE public.operator_factors (
    id uuid NOT NULL,
    operator_id uuid NOT NULL,
    type text NOT NULL,
    encrypted_secret bytea,
    key_id text,
    last_accepted_step bigint,
    recovery_code_hashes bytea[],
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_operator_factors_data_follows_type CHECK ((((type = 'totp'::text) AND (encrypted_secret IS NOT NULL) AND (key_id IS NOT NULL) AND (recovery_code_hashes IS NULL)) OR ((type = 'recovery_codes'::text) AND (encrypted_secret IS NULL) AND (key_id IS NULL) AND (last_accepted_step IS NULL) AND (recovery_code_hashes IS NOT NULL)))),
    CONSTRAINT ck_operator_factors_encrypted_secret_is_48_bytes CHECK ((length(encrypted_secret) = 48)),
    CONSTRAINT ck_operator_factors_key_id_is_16_hex_digits CHECK ((key_id ~ '^[0-9a-f]{16}$'::text)),
    CONSTRAINT ck_operator_factors_ten_recovery_codes CHECK ((cardinality(recovery_code_hashes) <= 10))
);

CREATE TABLE public.operator_invitations (
    id uuid NOT NULL,
    operator_id uuid NOT NULL,
    token_hash bytea NOT NULL,
    enrollment_code_hash bytea NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    accepted_at timestamp with time zone,
    revoked_at timestamp with time zone,
    CONSTRAINT ck_operator_invitations_accepted_or_revoked_not_both CHECK (((accepted_at IS NULL) OR (revoked_at IS NULL))),
    CONSTRAINT ck_operator_invitations_enrollment_code_hash_is_a_sha256 CHECK ((length(enrollment_code_hash) = 32)),
    CONSTRAINT ck_operator_invitations_token_hash_is_a_sha256 CHECK ((length(token_hash) = 32))
);

CREATE TABLE public.operator_pending_sign_ins (
    id uuid NOT NULL,
    operator_id uuid NOT NULL,
    token_hash bytea NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_operator_pending_sign_ins_expires_after_creation CHECK ((expires_at > created_at)),
    CONSTRAINT ck_operator_pending_sign_ins_token_hash_is_a_sha256 CHECK ((length(token_hash) = 32))
);

CREATE TABLE public.operator_sessions (
    id uuid NOT NULL,
    operator_id uuid NOT NULL,
    token_hash bytea NOT NULL,
    second_factor text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    second_factor_proved_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    CONSTRAINT ck_operator_sessions_expires_after_creation CHECK ((expires_at > created_at)),
    CONSTRAINT ck_operator_sessions_second_factor_is_known CHECK ((second_factor = ANY (ARRAY['totp'::text, 'recovery_code'::text]))),
    CONSTRAINT ck_operator_sessions_token_hash_is_a_sha256 CHECK ((length(token_hash) = 32))
);

CREATE TABLE public.operators (
    id uuid NOT NULL,
    email text NOT NULL,
    display_name text NOT NULL,
    role text NOT NULL,
    status text NOT NULL,
    language text NOT NULL,
    invited_by uuid,
    version bigint DEFAULT '1'::bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    suspended_at timestamp with time zone,
    last_sign_in_at timestamp with time zone,
    CONSTRAINT ck_operators_display_name_not_empty CHECK ((display_name <> ''::text)),
    CONSTRAINT ck_operators_email_is_normalized CHECK (((email = lower(btrim(email))) AND (POSITION(('@'::text) IN (email)) > 1) AND (octet_length(email) <= 254))),
    CONSTRAINT ck_operators_role_is_known CHECK ((role = ANY (ARRAY['support'::text, 'operations'::text, 'lead'::text]))),
    CONSTRAINT ck_operators_status_is_known CHECK ((status = ANY (ARRAY['invited'::text, 'active'::text, 'suspended'::text]))),
    CONSTRAINT ck_operators_suspended_has_its_instant CHECK (((status = 'suspended'::text) = (suspended_at IS NOT NULL))),
    CONSTRAINT ck_operators_version_positive CHECK ((version >= 1))
);

CREATE TABLE public.organizations (
    id uuid NOT NULL,
    is_personal boolean NOT NULL,
    personal_account_id uuid,
    name text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    version bigint DEFAULT 1 NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_organizations_name_follows_the_kind CHECK (((is_personal AND (name IS NULL)) OR ((NOT is_personal) AND (name IS NOT NULL) AND (name <> ''::text)))),
    CONSTRAINT ck_organizations_personal_has_its_account CHECK ((is_personal = (personal_account_id IS NOT NULL))),
    CONSTRAINT ck_organizations_version_positive CHECK ((version >= 1))
);

CREATE TABLE public.profiles (
    account_id uuid NOT NULL,
    display_name text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    version bigint DEFAULT 1 NOT NULL,
    CONSTRAINT ck_profiles_display_name_not_empty CHECK ((display_name <> ''::text)),
    CONSTRAINT ck_profiles_version_positive CHECK ((version >= 1))
);

CREATE TABLE public.project_identity (
    singleton boolean DEFAULT true NOT NULL,
    name text NOT NULL,
    CONSTRAINT ck_project_identity_single_row CHECK (singleton)
);

CREATE TABLE public.rate_limit_counters (
    key text NOT NULL,
    window_start timestamp with time zone NOT NULL,
    window_end timestamp with time zone NOT NULL,
    count bigint NOT NULL,
    CONSTRAINT ck_rate_limit_counters_count_positive CHECK ((count > 0)),
    CONSTRAINT ck_rate_limit_counters_window_ordered CHECK ((window_end > window_start))
);

CREATE TABLE public.sessions (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    token_hash bytea NOT NULL,
    transport text NOT NULL,
    aal bigint DEFAULT 1 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    reauthenticated_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    client_name text,
    CONSTRAINT ck_sessions_aal_known CHECK ((aal = ANY (ARRAY[(1)::bigint, (2)::bigint, (3)::bigint]))),
    CONSTRAINT ck_sessions_client_name_length CHECK (((client_name IS NULL) OR ((char_length(client_name) >= 1) AND (char_length(client_name) <= 100)))),
    CONSTRAINT ck_sessions_hash_is_32_bytes CHECK ((octet_length(token_hash) = 32)),
    CONSTRAINT ck_sessions_transport_known CHECK ((transport = ANY (ARRAY['cookie'::text, 'bearer'::text])))
);

CREATE TABLE public.sign_in_methods (
    id uuid NOT NULL,
    account_id uuid NOT NULL,
    issuer text NOT NULL,
    subject text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_sign_in_methods_local_subject_is_account_id CHECK (((issuer <> 'local'::text) OR (subject = (account_id)::text)))
);

CREATE TABLE public.terms_acceptances (
    account_id uuid NOT NULL,
    version text NOT NULL,
    accepted_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_terms_acceptances_version_not_empty CHECK ((version <> ''::text))
);

CREATE TABLE public.webhook_events (
    id uuid NOT NULL,
    provider text NOT NULL,
    delivery_id text NOT NULL,
    event_type text NOT NULL,
    payload text NOT NULL,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    processed_at timestamp with time zone
);

CREATE TRIGGER audit_events_recorded_at BEFORE INSERT ON public.audit_events FOR EACH ROW EXECUTE FUNCTION public.audit_events_set_recorded_at();

CREATE TRIGGER auth_events_recorded_at BEFORE INSERT ON public.auth_events FOR EACH ROW EXECUTE FUNCTION public.auth_events_set_recorded_at();

CREATE TRIGGER files_keep_published_description BEFORE UPDATE ON public.files FOR EACH ROW EXECUTE FUNCTION public.files_keep_published_description();

CREATE UNIQUE INDEX uq_invitations_one_open_per_address ON public.invitations USING btree (organization_id, email) WHERE ((accepted_at IS NULL) AND (revoked_at IS NULL));

CREATE UNIQUE INDEX uq_operator_factors_one_recovery_set ON public.operator_factors USING btree (operator_id) WHERE (type = 'recovery_codes'::text);

CREATE UNIQUE INDEX uq_operator_invitations_one_open_per_operator ON public.operator_invitations USING btree (operator_id) WHERE ((accepted_at IS NULL) AND (revoked_at IS NULL));

GRANT SELECT ON TABLE public.project_identity TO app_user;

GRANT SELECT,INSERT ON TABLE public.audit_events TO app_user;

GRANT SELECT,INSERT ON TABLE public.auth_events TO app_user;

GRANT SELECT,INSERT ON TABLE public.operators TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.files TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.idempotency_keys TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.invitations TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.item_attachments TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.items TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.memberships TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.operator_credentials TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.operator_factors TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.operator_invitations TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.operator_pending_sign_ins TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.operator_sessions TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.organizations TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.profiles TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.sign_in_methods TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.terms_acceptances TO app_user;

GRANT SELECT,INSERT,DELETE ON TABLE public.webhook_events TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_settings TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.auth_factors TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.auth_tokens TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.credentials TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.email_deliverability TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.oidc_exchanges TO app_user;

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.sessions TO app_user;

GRANT SELECT,INSERT,UPDATE ON TABLE public.accounts TO app_user;

GRANT SELECT,INSERT,UPDATE ON TABLE public.email_outbox TO app_user;

GRANT SELECT,INSERT,UPDATE ON TABLE public.rate_limit_counters TO app_user;

GRANT UPDATE(accepted_at) ON TABLE public.invitations TO app_user;

GRANT UPDATE(accepted_at) ON TABLE public.operator_invitations TO app_user;

GRANT UPDATE(content_hash) ON TABLE public.files TO app_user;

GRANT UPDATE(description) ON TABLE public.items TO app_user;

GRANT UPDATE(detected_type) ON TABLE public.files TO app_user;

GRANT UPDATE(display_name) ON TABLE public.profiles TO app_user;

GRANT UPDATE(expires_at) ON TABLE public.invitations TO app_user;

GRANT UPDATE(invited_by) ON TABLE public.invitations TO app_user;

GRANT UPDATE(last_accepted_step) ON TABLE public.operator_factors TO app_user;

GRANT UPDATE(last_seen_at) ON TABLE public.operator_sessions TO app_user;

GRANT UPDATE(last_sign_in_at) ON TABLE public.operators TO app_user;

GRANT UPDATE(name) ON TABLE public.organizations TO app_user;

GRANT UPDATE(password_hash) ON TABLE public.operator_credentials TO app_user;

GRANT UPDATE(processed_at) ON TABLE public.webhook_events TO app_user;

GRANT UPDATE(recovery_code_hashes) ON TABLE public.operator_factors TO app_user;

GRANT UPDATE(response_body) ON TABLE public.idempotency_keys TO app_user;

GRANT UPDATE(response_headers) ON TABLE public.idempotency_keys TO app_user;

GRANT UPDATE(response_status) ON TABLE public.idempotency_keys TO app_user;

GRANT UPDATE(revoked_at) ON TABLE public.invitations TO app_user;

GRANT UPDATE(role) ON TABLE public.memberships TO app_user;

GRANT UPDATE(second_factor_proved_at) ON TABLE public.operator_sessions TO app_user;

GRANT UPDATE(size_bytes) ON TABLE public.files TO app_user;

GRANT UPDATE(state) ON TABLE public.files TO app_user;

GRANT UPDATE(state) ON TABLE public.idempotency_keys TO app_user;

GRANT UPDATE(status) ON TABLE public.operators TO app_user;

GRANT UPDATE(title) ON TABLE public.items TO app_user;

GRANT UPDATE(token_hash) ON TABLE public.invitations TO app_user;

GRANT UPDATE(token_hash) ON TABLE public.operator_invitations TO app_user;

GRANT UPDATE(token_hash) ON TABLE public.operator_sessions TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.files TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.items TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.operator_credentials TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.operators TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.organizations TO app_user;

GRANT UPDATE(updated_at) ON TABLE public.profiles TO app_user;

GRANT UPDATE(upload_started_at) ON TABLE public.files TO app_user;

GRANT UPDATE(version) ON TABLE public.items TO app_user;

GRANT UPDATE(version) ON TABLE public.operators TO app_user;

GRANT UPDATE(version) ON TABLE public.organizations TO app_user;

GRANT UPDATE(version) ON TABLE public.profiles TO app_user;

REVOKE ALL ON FUNCTION public.purge_audit_events(batch_size integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.purge_audit_events(batch_size integer) TO app_user;

REVOKE ALL ON FUNCTION public.purge_auth_events(batch_size integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.purge_auth_events(batch_size integer) TO app_user;

REVOKE ALL ON FUNCTION public.purge_email_outbox(batch_size integer, retention_days integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.purge_email_outbox(batch_size integer, retention_days integer) TO app_user;

REVOKE ALL ON FUNCTION public.purge_rate_limit_counters(batch_size integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.purge_rate_limit_counters(batch_size integer) TO app_user;

REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO app_user;
