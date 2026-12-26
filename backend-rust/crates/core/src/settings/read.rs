//! What each setting reads, group by group, and which values go together.

use std::collections::HashSet;
use std::ops::Bound::{self, Excluded, Included, Unbounded};
use std::ops::RangeInclusive;
use std::path::PathBuf;

use secrecy::SecretString;
use url::Url;

use super::{
    DatabaseSettings, EmailChangeLimits, EmailProvider, EmailRequestLimits, EmailSettings,
    Environment, FileStorageLocation, FileStorageSettings, InvitationLimits, LinkLifetimes,
    LogLevel, OidcSettings, OperatorLimits, OperatorSettings, OrganizationRefusalLimits,
    PasswordHashSettings, RateLimitSettings, ReauthenticationLimits, ResendSettings,
    S3BucketSettings, ServerSettings, SessionSettings, Settings, SignInLimits, TelemetrySettings,
    TracesSampler,
};
use crate::flags::{FlagDefinition, UnsetFlags, enabled_flags};
use crate::variables::{InvalidVariable, Reader};

const AT_LEAST_ONE: RangeInclusive<u32> = 1..=u32::MAX;
const WINDOW_SECONDS: RangeInclusive<u32> = 1..=86_400;
const ATTEMPTS: RangeInclusive<u32> = 1..=10_000;
/// PostgreSQL and JSON readers hold a size in a signed number.
const SIZE_BYTES: RangeInclusive<u64> = 1..=i64::MAX.unsigned_abs();
const PORTS: RangeInclusive<u16> = 1..=u16::MAX;
const ABOVE_ZERO: (Bound<f64>, Bound<f64>) = (Excluded(0.0), Unbounded);
const ABOVE_ZERO_REQUIREMENT: &str = "be a number of seconds above 0";
const KEY_MINIMUM_LENGTH: usize = 16;
const ORIGIN_REQUIREMENT: &str =
    "be an http or https address with no credentials, path, query or fragment";
const ADDRESS_REQUIREMENT: &str = "be an http or https address with no query or fragment";

pub(super) fn read_settings(
    reader: &mut Reader,
    flags: &[FlagDefinition],
) -> Result<Settings, InvalidVariable> {
    let environment = reader.choice(
        "APP_ENVIRONMENT",
        "production",
        &[
            ("development", Environment::Development),
            ("test", Environment::Test),
            ("production", Environment::Production),
        ],
    )?;
    let unset_flags = match environment {
        Environment::Test => UnsetFlags::AreOn,
        Environment::Development | Environment::Production => UnsetFlags::TakeTheirDefault,
    };
    let public_url = reader.optional("text", "APP_PUBLIC_URL", ORIGIN_REQUIREMENT, parse_origin)?;
    let oidc = read_oidc(reader, public_url.is_some())?;
    Ok(Settings {
        environment,
        flags: enabled_flags(flags, reader.variables(), unset_flags)?,
        application_name: reader.parsed(
            "text",
            "APP_APPLICATION_NAME",
            "Application",
            "have 1 to 100 characters",
            |text| text_of_length(text, 1..=100),
        )?,
        public_url,
        enabled_locales: reader.parsed(
            "list",
            "ENABLED_LOCALES",
            "en",
            "be distinct language codes such as en or fr-CA, separated by commas",
            parse_locales,
        )?,
        database: read_database(reader)?,
        server: read_server(reader)?,
        email: read_email(reader)?,
        password_hash: read_password_hash(reader)?,
        session: read_session(reader)?,
        link_lifetimes: read_link_lifetimes(reader)?,
        password_minimum_length: reader.integer("APP_PASSWORD_MINIMUM_LENGTH", "12", 8..=128)?,
        terms_version: reader.parsed(
            "text",
            "APP_TERMS_VERSION",
            "1",
            "be 1 to 64 letters, digits, ., _ or -",
            |text| text_of_length(text, 1..=64).filter(|text| has_only(text, "._-")),
        )?,
        rate_limits: read_rate_limits(reader)?,
        oidc,
        file_storage: read_file_storage(reader)?,
        operators: read_operators(reader)?,
        max_organizations_per_account: reader.integer(
            "APP_MAX_ORGANIZATIONS_PER_ACCOUNT",
            "20",
            1..=1000,
        )?,
        item_attachments_max: reader.integer("APP_ITEM_ATTACHMENTS_MAX", "20", 1..=50)?,
        export_max_size_bytes: reader.integer(
            "APP_EXPORT_MAX_SIZE_BYTES",
            "1073741824",
            SIZE_BYTES,
        )?,
        telemetry: read_telemetry(reader)?,
    })
}

fn read_database(reader: &mut Reader) -> Result<DatabaseSettings, InvalidVariable> {
    Ok(DatabaseSettings {
        url: reader.optional_text("url", "APP_DATABASE_URL")?,
        migration_url: reader.optional_text("url", "APP_MIGRATION_DATABASE_URL")?,
        application_role: reader.optional_text("text", "APP_DATABASE_APPLICATION_ROLE")?,
        pool_size: reader.integer("APP_DATABASE_POOL_SIZE", "10", AT_LEAST_ONE)?,
        max_overflow: reader.integer("APP_DATABASE_MAX_OVERFLOW", "5", 0..=u32::MAX)?,
        pool_timeout: reader.seconds(
            "APP_DATABASE_POOL_TIMEOUT_SECONDS",
            "5.0",
            ABOVE_ZERO,
            ABOVE_ZERO_REQUIREMENT,
        )?,
        pool_recycle: reader.whole_seconds(
            "APP_DATABASE_POOL_RECYCLE_SECONDS",
            "1800",
            AT_LEAST_ONE,
        )?,
        readiness_timeout: reader.seconds(
            "APP_READINESS_TIMEOUT_SECONDS",
            "1.5",
            ABOVE_ZERO,
            ABOVE_ZERO_REQUIREMENT,
        )?,
    })
}

fn read_server(reader: &mut Reader) -> Result<ServerSettings, InvalidVariable> {
    let server = ServerSettings {
        host: reader.text("APP_HOST", "127.0.0.1")?,
        port: reader.integer("APP_PORT", "8000", PORTS)?,
        trusted_proxy_addresses: reader.text("APP_TRUSTED_PROXY_ADDRESSES", "127.0.0.1,::1")?,
        keep_alive_timeout: reader.whole_seconds(
            "APP_KEEP_ALIVE_TIMEOUT_SECONDS",
            "5",
            AT_LEAST_ONE,
        )?,
        shutdown_drain: reader.seconds(
            "APP_SHUTDOWN_DRAIN_SECONDS",
            "5.0",
            0.0..,
            "be a number of seconds, 0 or more",
        )?,
        shutdown_timeout: reader.whole_seconds(
            "APP_SHUTDOWN_TIMEOUT_SECONDS",
            "15",
            AT_LEAST_ONE,
        )?,
        platform_grace_period: reader.whole_seconds(
            "APP_PLATFORM_GRACE_PERIOD_SECONDS",
            "30",
            AT_LEAST_ONE,
        )?,
        frontend_directory: reader.optional_text("path", "APP_FRONTEND_DIRECTORY")?,
    };
    // Otherwise the platform kills the process in the middle of its shutdown.
    if server
        .shutdown_drain
        .saturating_add(server.shutdown_timeout)
        >= server.platform_grace_period
    {
        return Err(InvalidVariable::new(
            "APP_PLATFORM_GRACE_PERIOD_SECONDS",
            "be above APP_SHUTDOWN_DRAIN_SECONDS plus APP_SHUTDOWN_TIMEOUT_SECONDS",
        ));
    }
    Ok(server)
}

fn read_email(reader: &mut Reader) -> Result<EmailSettings, InvalidVariable> {
    Ok(EmailSettings {
        smtp_host: reader.optional_text("text", "APP_EMAIL_SMTP_HOST")?,
        smtp_port: reader.integer("APP_EMAIL_SMTP_PORT", "1025", PORTS)?,
        smtp_timeout: reader.seconds(
            "APP_EMAIL_SMTP_TIMEOUT_SECONDS",
            "10.0",
            ABOVE_ZERO,
            ABOVE_ZERO_REQUIREMENT,
        )?,
        from_address: reader.text("APP_EMAIL_FROM_ADDRESS", "noreply@localhost")?,
        provider: read_email_provider(reader)?,
        resend_webhook_secrets: reader
            .optional(
                "text",
                "APP_EMAIL_RESEND_WEBHOOK_SECRETS",
                "be one or more secrets of the form whsec_<base64>, separated by commas",
                parse_webhook_secrets,
            )?
            .unwrap_or_default(),
    })
}

/// The provider's variables are read, and refused, even when the mail server sends the emails.
fn read_email_provider(reader: &mut Reader) -> Result<EmailProvider, InvalidVariable> {
    let is_resend = reader.choice(
        "APP_EMAIL_PROVIDER",
        "smtp",
        &[("smtp", false), ("resend", true)],
    )?;
    let api_key: Option<SecretString> = reader.optional_text("text", "APP_EMAIL_RESEND_API_KEY")?;
    let base_url = reader.parsed(
        "text",
        "APP_EMAIL_RESEND_BASE_URL",
        "https://api.resend.com",
        ADDRESS_REQUIREMENT,
        parse_address_as_written,
    )?;
    let timeout = reader.seconds(
        "APP_EMAIL_RESEND_TIMEOUT_SECONDS",
        "10.0",
        (Excluded(0.0), Included(60.0)),
        "be a number of seconds above 0, at most 60",
    )?;
    if !is_resend {
        return Ok(EmailProvider::Smtp);
    }
    Ok(EmailProvider::Resend(ResendSettings {
        api_key: api_key.ok_or_else(|| {
            InvalidVariable::new(
                "APP_EMAIL_RESEND_API_KEY",
                "be set when APP_EMAIL_PROVIDER is resend",
            )
        })?,
        base_url,
        timeout,
    }))
}

fn read_password_hash(reader: &mut Reader) -> Result<PasswordHashSettings, InvalidVariable> {
    let cost = PasswordHashSettings {
        memory_kib: reader.integer("APP_ARGON2_MEMORY_KIB", "19456", AT_LEAST_ONE)?,
        time_cost: reader.integer("APP_ARGON2_TIME_COST", "2", AT_LEAST_ONE)?,
        parallelism: reader.integer("APP_ARGON2_PARALLELISM", "1", AT_LEAST_ONE)?,
        memory_budget_mib: reader.integer("APP_ARGON2_MEMORY_BUDGET_MIB", "256", AT_LEAST_ONE)?,
        processes: reader.integer("APP_ARGON2_PROCESSES", "1", AT_LEAST_ONE)?,
    };
    if cost.memory_kib / 8 < cost.parallelism {
        return Err(InvalidVariable::new(
            "APP_ARGON2_MEMORY_KIB",
            "be at least 8 times APP_ARGON2_PARALLELISM",
        ));
    }
    Ok(cost)
}

fn read_session(reader: &mut Reader) -> Result<SessionSettings, InvalidVariable> {
    let session = SessionSettings {
        cookie_name: reader.parsed(
            "text",
            "APP_SESSION_COOKIE_NAME",
            "__Host-session",
            "be letters, digits, - and _",
            |text| (!text.is_empty() && has_only(text, "-_")).then(|| text.to_owned()),
        )?,
        cookie_secure: reader.boolean("APP_SESSION_COOKIE_SECURE", "true")?,
        bearer_enabled: reader.boolean("APP_BEARER_SESSIONS_ENABLED", "false")?,
        absolute_lifetime: reader.whole_seconds(
            "APP_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            "7776000",
            AT_LEAST_ONE,
        )?,
        idle_lifetime: reader.whole_seconds(
            "APP_SESSION_IDLE_LIFETIME_SECONDS",
            "1209600",
            AT_LEAST_ONE,
        )?,
        bearer_absolute_lifetime: reader.whole_seconds(
            "APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            "31536000",
            AT_LEAST_ONE,
        )?,
        bearer_idle_lifetime: reader.whole_seconds(
            "APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS",
            "7776000",
            AT_LEAST_ONE,
        )?,
        reauthentication_max_age: reader.whole_seconds(
            "APP_REAUTHENTICATION_MAX_AGE_SECONDS",
            "600",
            AT_LEAST_ONE,
        )?,
        reauthentication_code_lifetime: reader.whole_seconds(
            "APP_REAUTHENTICATION_CODE_LIFETIME_SECONDS",
            "600",
            AT_LEAST_ONE,
        )?,
    };
    // A browser refuses such a cookie, so nobody could sign in.
    if session.cookie_name.starts_with("__Host-") && !session.cookie_secure {
        return Err(InvalidVariable::new(
            "APP_SESSION_COOKIE_SECURE",
            "be true when APP_SESSION_COOKIE_NAME starts with __Host-",
        ));
    }
    // An idle lifetime above the absolute one never applies: it is a mistake.
    if session.absolute_lifetime < session.idle_lifetime {
        return Err(InvalidVariable::new(
            "APP_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            "be at least APP_SESSION_IDLE_LIFETIME_SECONDS",
        ));
    }
    if session.bearer_absolute_lifetime < session.bearer_idle_lifetime {
        return Err(InvalidVariable::new(
            "APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            "be at least APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS",
        ));
    }
    Ok(session)
}

fn read_link_lifetimes(reader: &mut Reader) -> Result<LinkLifetimes, InvalidVariable> {
    let mut lifetime = |name, default| reader.whole_seconds(name, default, AT_LEAST_ONE);
    Ok(LinkLifetimes {
        sign_up: lifetime("APP_SIGN_UP_LINK_LIFETIME_SECONDS", "86400")?,
        password_reset: lifetime("APP_RESET_LINK_LIFETIME_SECONDS", "1800")?,
        email_change: lifetime("APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS", "1800")?,
        invitation: lifetime("APP_INVITATION_LIFETIME_SECONDS", "604800")?,
    })
}

fn read_rate_limits(reader: &mut Reader) -> Result<RateLimitSettings, InvalidVariable> {
    Ok(RateLimitSettings {
        secret: reader.optional_secret("APP_RATE_LIMIT_SECRET", KEY_MINIMUM_LENGTH)?,
        timeout: reader.seconds(
            "APP_RATE_LIMIT_TIMEOUT_SECONDS",
            "2.0",
            0.05..=30.0,
            "be a number of seconds from 0.05 to 30",
        )?,
        sign_in: read_sign_in_limits(reader)?,
        sign_up: read_email_request_limits(
            reader,
            [
                "APP_RATE_LIMIT_SIGN_UP_WINDOW_SECONDS",
                "APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX",
                "APP_RATE_LIMIT_SIGN_UP_EMAIL_MAX",
            ],
        )?,
        password_reset: read_email_request_limits(
            reader,
            [
                "APP_RATE_LIMIT_RESET_WINDOW_SECONDS",
                "APP_RATE_LIMIT_RESET_ADDRESS_MAX",
                "APP_RATE_LIMIT_RESET_EMAIL_MAX",
            ],
        )?,
        invitation: InvitationLimits {
            window: reader.whole_seconds(
                "APP_RATE_LIMIT_INVITATION_WINDOW_SECONDS",
                "3600",
                WINDOW_SECONDS,
            )?,
            organization_max: reader.integer("APP_RATE_LIMIT_INVITATION_MAX", "30", ATTEMPTS)?,
            sender_max: reader.integer("APP_RATE_LIMIT_INVITATION_SENDER_MAX", "60", ATTEMPTS)?,
        },
        organization_refusal: OrganizationRefusalLimits {
            window: reader.whole_seconds(
                "APP_RATE_LIMIT_ORGANIZATION_REFUSAL_WINDOW_SECONDS",
                "900",
                WINDOW_SECONDS,
            )?,
            max: reader.integer("APP_RATE_LIMIT_ORGANIZATION_REFUSAL_MAX", "30", ATTEMPTS)?,
        },
        reauthentication: read_reauthentication_limits(
            reader,
            ("APP_RATE_LIMIT_REAUTHENTICATE_WINDOW_SECONDS", "900"),
            ("APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX", "30"),
            ("APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX", "5"),
            3..=10_000,
        )?,
        reauthentication_code: read_reauthentication_limits(
            reader,
            (
                "APP_RATE_LIMIT_REAUTHENTICATION_CODE_WINDOW_SECONDS",
                "3600",
            ),
            ("APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX", "10"),
            ("APP_RATE_LIMIT_REAUTHENTICATION_CODE_ACCOUNT_MAX", "5"),
            ATTEMPTS,
        )?,
        email_change: read_email_change_limits(reader)?,
        // A deployment can only make the first two stricter (ADR-0116).
        operator: OperatorLimits {
            window: reader.whole_seconds(
                "APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS",
                "900",
                900..=86_400,
            )?,
            attempt_max: reader.integer("APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX", "5", 3..=5)?,
            address_max: reader.integer("APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX", "30", 5..=10_000)?,
        },
    })
}

/// The pair is the strict limit, the email alone is looser, the address looser still (ADR-0085).
fn read_sign_in_limits(reader: &mut Reader) -> Result<SignInLimits, InvalidVariable> {
    let limits = SignInLimits {
        window: reader.whole_seconds(
            "APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS",
            "900",
            WINDOW_SECONDS,
        )?,
        address_max: reader.integer("APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX", "30", ATTEMPTS)?,
        email_max: reader.integer("APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX", "10", ATTEMPTS)?,
        pair_max: reader.integer("APP_RATE_LIMIT_SIGN_IN_PAIR_MAX", "5", 3..=10_000)?,
    };
    if limits.email_max < limits.pair_max {
        return Err(InvalidVariable::new(
            "APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX",
            "be at least APP_RATE_LIMIT_SIGN_IN_PAIR_MAX",
        ));
    }
    if limits.address_max < limits.email_max {
        return Err(InvalidVariable::new(
            "APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX",
            "be at least APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX",
        ));
    }
    Ok(limits)
}

fn read_email_request_limits(
    reader: &mut Reader,
    [window, address_max, email_max]: [&'static str; 3],
) -> Result<EmailRequestLimits, InvalidVariable> {
    let limits = EmailRequestLimits {
        window: reader.whole_seconds(window, "3600", WINDOW_SECONDS)?,
        address_max: reader.integer(address_max, "10", ATTEMPTS)?,
        email_max: reader.integer(email_max, "3", ATTEMPTS)?,
    };
    if limits.address_max < limits.email_max {
        return Err(InvalidVariable::new(
            address_max,
            format!("be at least {email_max}"),
        ));
    }
    Ok(limits)
}

/// Each variable comes with its default.
fn read_reauthentication_limits(
    reader: &mut Reader,
    (window, default_window): (&'static str, &'static str),
    (address_max, default_address_max): (&'static str, &'static str),
    (account_max, default_account_max): (&'static str, &'static str),
    account_attempts: RangeInclusive<u32>,
) -> Result<ReauthenticationLimits, InvalidVariable> {
    let limits = ReauthenticationLimits {
        window: reader.whole_seconds(window, default_window, WINDOW_SECONDS)?,
        address_max: reader.integer(address_max, default_address_max, ATTEMPTS)?,
        account_max: reader.integer(account_max, default_account_max, account_attempts)?,
    };
    if limits.address_max < limits.account_max {
        return Err(InvalidVariable::new(
            address_max,
            format!("be at least {account_max}"),
        ));
    }
    Ok(limits)
}

fn read_email_change_limits(reader: &mut Reader) -> Result<EmailChangeLimits, InvalidVariable> {
    let limits = EmailChangeLimits {
        window: reader.whole_seconds(
            "APP_RATE_LIMIT_EMAIL_CHANGE_WINDOW_SECONDS",
            "3600",
            WINDOW_SECONDS,
        )?,
        account_max: reader.integer("APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX", "5", ATTEMPTS)?,
        email_max: reader.integer("APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX", "3", ATTEMPTS)?,
    };
    if limits.account_max < limits.email_max {
        return Err(InvalidVariable::new(
            "APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX",
            "be at least APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX",
        ));
    }
    Ok(limits)
}

/// All of the provider's variables or none of them: half of them is a typing error, which would
/// otherwise show as a sign-in that is missing with no word of why (ADR-0017).
fn read_oidc(
    reader: &mut Reader,
    has_public_url: bool,
) -> Result<Option<OidcSettings>, InvalidVariable> {
    let issuer = reader.optional(
        "text",
        "APP_OIDC_ISSUER",
        ADDRESS_REQUIREMENT,
        parse_address_as_written,
    )?;
    let client_id = reader.optional(
        "text",
        "APP_OIDC_CLIENT_ID",
        "have 1 to 255 characters",
        |text| text_of_length(text, 1..=255),
    )?;
    let client_secret: Option<SecretString> =
        reader.optional_text("text", "APP_OIDC_CLIENT_SECRET")?;
    let timeout = reader.seconds(
        "APP_OIDC_TIMEOUT_SECONDS",
        "5.0",
        (Excluded(0.0), Included(60.0)),
        "be a number of seconds above 0, at most 60",
    )?;
    if issuer.is_none() && client_id.is_none() && client_secret.is_none() {
        return Ok(None);
    }
    let missing = |name| InvalidVariable::new(name, "be set with the other APP_OIDC_* variables");
    let oidc = OidcSettings {
        issuer: issuer.ok_or_else(|| missing("APP_OIDC_ISSUER"))?,
        client_id: client_id.ok_or_else(|| missing("APP_OIDC_CLIENT_ID"))?,
        client_secret: client_secret.ok_or_else(|| missing("APP_OIDC_CLIENT_SECRET"))?,
        timeout,
    };
    if !has_public_url {
        return Err(InvalidVariable::new(
            "APP_PUBLIC_URL",
            "be set with APP_OIDC_ISSUER: the provider returns to that address",
        ));
    }
    Ok(Some(oidc))
}

fn read_file_storage(reader: &mut Reader) -> Result<FileStorageSettings, InvalidVariable> {
    let directory: Option<PathBuf> = reader.optional_text("path", "APP_STORAGE_DIRECTORY")?;
    let signing_secret =
        reader.optional_secret("APP_STORAGE_SIGNING_SECRET", KEY_MINIMUM_LENGTH)?;
    let bucket = read_s3_bucket(reader)?;
    let location = match (directory, bucket) {
        (Some(_), Some(_)) => {
            return Err(InvalidVariable::new(
                "APP_STORAGE_DIRECTORY",
                "not be set with APP_STORAGE_S3_BUCKET: files are stored in one place",
            ));
        }
        (Some(directory), None) => Some(FileStorageLocation::Directory(directory)),
        (None, Some(bucket)) => Some(FileStorageLocation::S3Bucket(bucket)),
        (None, None) => None,
    };
    Ok(FileStorageSettings {
        location,
        signing_secret,
        max_bytes_per_organization: reader.integer(
            "APP_STORAGE_MAX_BYTES_PER_ORGANIZATION",
            "1073741824",
            SIZE_BYTES,
        )?,
        max_pending_uploads_per_organization: reader.integer(
            "APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION",
            "50",
            1..=10_000,
        )?,
    })
}

fn read_s3_bucket(reader: &mut Reader) -> Result<Option<S3BucketSettings>, InvalidVariable> {
    let bucket = reader.optional(
        "text",
        "APP_STORAGE_S3_BUCKET",
        "have 1 to 255 characters",
        |text| text_of_length(text, 1..=255),
    )?;
    let endpoint = reader.optional(
        "text",
        "APP_STORAGE_S3_ENDPOINT",
        ORIGIN_REQUIREMENT,
        parse_origin,
    )?;
    let region = reader.parsed(
        "text",
        "APP_STORAGE_S3_REGION",
        "us-east-1",
        "have 1 to 64 characters",
        |text| text_of_length(text, 1..=64),
    )?;
    let access_key_id: Option<String> =
        reader.optional_text("text", "APP_STORAGE_S3_ACCESS_KEY_ID")?;
    let secret_access_key: Option<SecretString> =
        reader.optional_text("text", "APP_STORAGE_S3_SECRET_ACCESS_KEY")?;

    let Some(bucket) = bucket else {
        let is_half_set = endpoint.is_some()
            || access_key_id.is_some()
            || secret_access_key.is_some()
            || reader.variables().contains_key("APP_STORAGE_S3_REGION");
        return if is_half_set {
            Err(InvalidVariable::new(
                "APP_STORAGE_S3_BUCKET",
                "be set with the other APP_STORAGE_S3_* variables",
            ))
        } else {
            Ok(None)
        };
    };
    let missing = |name| InvalidVariable::new(name, "be set with APP_STORAGE_S3_BUCKET");
    Ok(Some(S3BucketSettings {
        bucket,
        endpoint,
        region,
        access_key_id: access_key_id.ok_or_else(|| missing("APP_STORAGE_S3_ACCESS_KEY_ID"))?,
        secret_access_key: secret_access_key
            .ok_or_else(|| missing("APP_STORAGE_S3_SECRET_ACCESS_KEY"))?,
    }))
}

fn read_operators(reader: &mut Reader) -> Result<OperatorSettings, InvalidVariable> {
    Ok(OperatorSettings {
        backoffice_url: reader.optional(
            "text",
            "APP_BACKOFFICE_URL",
            ORIGIN_REQUIREMENT,
            parse_origin,
        )?,
        fixed_totp_secret: reader.optional(
            "text",
            "APP_OPERATOR_FIXED_TOTP_SECRET",
            "be 20 bytes in base32, 32 uppercase characters",
            parse_totp_secret,
        )?,
        totp_key: reader.optional(
            "text",
            "APP_OPERATOR_TOTP_KEY",
            "be 32 bytes in base64",
            |text| (base64_length(text) == Some(32)).then(|| text.into()),
        )?,
        // A deployment can only shorten them (ADR-0116).
        session_idle_lifetime: reader.whole_seconds(
            "APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS",
            "1800",
            300..=1800,
        )?,
        session_absolute_lifetime: reader.whole_seconds(
            "APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            "43200",
            300..=43_200,
        )?,
    })
}

fn read_telemetry(reader: &mut Reader) -> Result<TelemetrySettings, InvalidVariable> {
    Ok(TelemetrySettings {
        log_level: reader.choice(
            "APP_LOG_LEVEL",
            "INFO",
            &[
                ("DEBUG", LogLevel::Debug),
                ("INFO", LogLevel::Info),
                ("WARNING", LogLevel::Warning),
                ("ERROR", LogLevel::Error),
                ("CRITICAL", LogLevel::Critical),
            ],
        )?,
        service_name: reader.text("OTEL_SERVICE_NAME", "app")?,
        traces_sampler: reader.parsed(
            "enum",
            "OTEL_TRACES_SAMPLER",
            "parentbased_always_on",
            "be the name of a sampler listed in contract/settings.md",
            parse_sampler,
        )?,
        traces_sampler_ratio: reader.parsed(
            "number",
            "OTEL_TRACES_SAMPLER_ARG",
            "1.0",
            "be a number from 0 to 1",
            |text| {
                text.parse()
                    .ok()
                    .filter(|ratio| (0.0..=1.0).contains(ratio))
            },
        )?,
        endpoint: reader.optional_text("text", "OTEL_EXPORTER_OTLP_ENDPOINT")?,
        traces_endpoint: reader.optional_text("text", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")?,
        metrics_endpoint: reader.optional_text("text", "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")?,
    })
}

fn parse_sampler(text: &str) -> Option<TracesSampler> {
    match text.to_ascii_lowercase().as_str() {
        "always_on" => Some(TracesSampler::AlwaysOn),
        "always_off" => Some(TracesSampler::AlwaysOff),
        "traceidratio" => Some(TracesSampler::TraceIdRatio),
        "parentbased_always_on" => Some(TracesSampler::ParentBasedAlwaysOn),
        "parentbased_always_off" => Some(TracesSampler::ParentBasedAlwaysOff),
        "parentbased_traceidratio" => Some(TracesSampler::ParentBasedTraceIdRatio),
        _ => None,
    }
}

fn text_of_length(text: &str, characters: RangeInclusive<usize>) -> Option<String> {
    characters
        .contains(&text.chars().count())
        .then(|| text.to_owned())
}

/// Whether the text holds only ASCII letters, digits and these other characters.
fn has_only(text: &str, others: &str) -> bool {
    text.chars()
        .all(|character| character.is_ascii_alphanumeric() || others.contains(character))
}

/// 20 bytes in base32: 32 characters, with no padding.
fn parse_totp_secret(text: &str) -> Option<SecretString> {
    let is_base32 = |digit: u8| matches!(digit, b'A'..=b'Z' | b'2'..=b'7');
    (text.len() == 32 && text.bytes().all(is_base32)).then(|| text.into())
}

/// How many bytes a text of standard base64 holds, or none when it is not base64.
fn base64_length(text: &str) -> Option<usize> {
    let digits = text.trim_end_matches('=');
    let padding = text.len() - digits.len();
    (text.len().is_multiple_of(4) && padding <= 2 && has_only(digits, "+/"))
        .then(|| text.len() / 4 * 3 - padding)
}

/// A piece with nothing in it, as after a final comma, is skipped.
fn parse_webhook_secrets(text: &str) -> Option<Vec<SecretString>> {
    let secrets: Vec<_> = text
        .split(',')
        .map(str::trim)
        .filter(|secret| !secret.is_empty())
        .collect();
    let is_secret = |secret: &&str| {
        secret
            .strip_prefix("whsec_")
            .and_then(base64_length)
            .is_some_and(|bytes| bytes > 0)
    };
    (!secrets.is_empty() && secrets.iter().all(is_secret))
        .then(|| secrets.into_iter().map(SecretString::from).collect())
}

/// An `http` or `https` address, with what follows its `://` as it was written.
///
/// The library repairs what it can: it drops spaces, adds a missing `//` and reads `///` as `//`.
/// A setting is refused instead, so the text is checked beside it.
pub(crate) fn parse_address(text: &str) -> Option<(&str, Url)> {
    let (scheme, rest) = text.split_once("://")?;
    let is_as_written = ["http", "https"]
        .iter()
        .any(|known| scheme.eq_ignore_ascii_case(known))
        && !rest.starts_with(['/', '\\'])
        && !text.contains(|character: char| character.is_whitespace() || character.is_control());
    let address = Url::parse(text).ok()?;
    (is_as_written && address.fragment().is_none()).then_some((rest, address))
}

/// The address reduced to what a browser calls its origin: no final `/`, no default port.
///
/// The path is looked for in the text: the library reduces `/tenant/..` to no path at all.
fn parse_origin(text: &str) -> Option<String> {
    let (rest, address) = parse_address(text)?;
    let authority = rest.strip_suffix('/').unwrap_or(rest);
    (!authority.contains(['/', '\\', '?', '#', '@']))
        .then(|| address.origin().ascii_serialization())
}

fn parse_address_as_written(text: &str) -> Option<String> {
    parse_address(text)
        .filter(|(_, address)| address.query().is_none())
        .map(|_| text.to_owned())
}

/// `en, fr-CA`: two or three small letters, then parts of 2 to 8 letters or digits.
fn parse_locales(text: &str) -> Option<Vec<String>> {
    let codes: Vec<_> = text.split(',').map(str::trim).collect();
    let are_distinct = codes.iter().collect::<HashSet<_>>().len() == codes.len();
    (are_distinct && codes.iter().all(|code| is_language_code(code)))
        .then(|| codes.into_iter().map(str::to_owned).collect())
}

fn is_language_code(code: &str) -> bool {
    let mut parts = code.split('-');
    parts.next().is_some_and(|language| {
        (2..=3).contains(&language.len())
            && language.bytes().all(|letter| letter.is_ascii_lowercase())
    }) && parts.all(|part| (2..=8).contains(&part.len()) && has_only(part, ""))
}
