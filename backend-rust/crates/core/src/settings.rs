//! The settings of the process, read once at start into one typed value (RUST-R5, RUST-D53).
//!
//! `contract/settings.md` names each variable with its type, its default and its meaning, and a
//! test compares it with what is read here. What only production refuses is not checked yet.

use std::path::PathBuf;
use std::time::Duration;

use secrecy::SecretString;

use crate::flags::{EnabledFlags, FLAGS};
use crate::variables::{InvalidVariable, Reader, Variables};
pub(crate) use read::parse_address;
use read::read_settings;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Environment {
    Development,
    Test,
    Production,
}

/// Each secret is a `SecretString`, which the debug format does not show.
#[derive(Clone, Debug)]
pub struct Settings {
    pub environment: Environment,
    pub flags: EnabledFlags,
    pub application_name: String,
    /// The origin people use, without a final `/`: the base of the links in the emails.
    pub public_url: Option<String>,
    pub enabled_locales: Vec<String>,
    pub database: DatabaseSettings,
    pub server: ServerSettings,
    pub email: EmailSettings,
    pub password_hash: PasswordHashSettings,
    pub session: SessionSettings,
    pub link_lifetimes: LinkLifetimes,
    pub password_minimum_length: u32,
    pub terms_version: String,
    pub rate_limits: RateLimitSettings,
    /// None: no sign-in through a provider.
    pub oidc: Option<OidcSettings>,
    pub file_storage: FileStorageSettings,
    pub operators: OperatorSettings,
    pub max_organizations_per_account: u32,
    pub item_attachments_max: u32,
    pub export_max_size_bytes: u64,
    pub telemetry: TelemetrySettings,
}

#[derive(Clone, Debug)]
pub struct DatabaseSettings {
    pub url: Option<SecretString>,
    pub migration_url: Option<SecretString>,
    pub application_role: Option<String>,
    pub pool_size: u32,
    pub max_overflow: u32,
    pub pool_timeout: Duration,
    pub pool_recycle: Duration,
    pub readiness_timeout: Duration,
}

#[derive(Clone, Debug)]
pub struct ServerSettings {
    pub host: String,
    pub port: u16,
    pub trusted_proxy_addresses: String,
    pub keep_alive_timeout: Duration,
    pub shutdown_drain: Duration,
    pub shutdown_timeout: Duration,
    pub platform_grace_period: Duration,
    pub frontend_directory: Option<PathBuf>,
}

#[derive(Clone, Debug)]
pub struct EmailSettings {
    pub smtp_host: Option<String>,
    pub smtp_port: u16,
    pub smtp_timeout: Duration,
    pub from_address: String,
    pub provider: EmailProvider,
    /// Each `whsec_` and base64, any of them accepted; none: no delivery event is received.
    pub resend_webhook_secrets: Vec<SecretString>,
}

/// What sends the emails.
#[derive(Clone, Debug)]
pub enum EmailProvider {
    /// The mail server of the settings above.
    Smtp,
    Resend(ResendSettings),
}

#[derive(Clone, Debug)]
pub struct ResendSettings {
    pub api_key: SecretString,
    pub base_url: String,
    pub timeout: Duration,
}

/// The cost of one Argon2id hash, and the memory that hashes made at once share.
#[derive(Clone, Copy, Debug)]
pub struct PasswordHashSettings {
    pub memory_kib: u32,
    pub time_cost: u32,
    pub parallelism: u32,
    pub memory_budget_mib: u32,
    pub processes: u32,
}

#[derive(Clone, Debug)]
pub struct SessionSettings {
    pub cookie_name: String,
    pub cookie_secure: bool,
    /// Whether a client that is not a browser can sign in and send its token (ADR-0107).
    pub bearer_enabled: bool,
    pub absolute_lifetime: Duration,
    pub idle_lifetime: Duration,
    pub bearer_absolute_lifetime: Duration,
    pub bearer_idle_lifetime: Duration,
    pub reauthentication_max_age: Duration,
    /// How long the code emailed to an account with no password can be used.
    pub reauthentication_code_lifetime: Duration,
}

#[derive(Clone, Copy, Debug)]
pub struct LinkLifetimes {
    pub sign_up: Duration,
    pub password_reset: Duration,
    pub email_change: Duration,
    pub invitation: Duration,
}

#[derive(Clone, Debug)]
pub struct RateLimitSettings {
    pub secret: Option<SecretString>,
    pub timeout: Duration,
    pub sign_in: SignInLimits,
    pub sign_up: EmailRequestLimits,
    pub password_reset: EmailRequestLimits,
    pub invitation: InvitationLimits,
    pub organization_refusal: OrganizationRefusalLimits,
    pub reauthentication: ReauthenticationLimits,
    pub reauthentication_code: ReauthenticationLimits,
    pub email_change: EmailChangeLimits,
    pub operator: OperatorLimits,
}

#[derive(Clone, Copy, Debug)]
pub struct SignInLimits {
    pub window: Duration,
    pub address_max: u32,
    pub email_max: u32,
    pub pair_max: u32,
}

/// The limits of a request that sends an email.
#[derive(Clone, Copy, Debug)]
pub struct EmailRequestLimits {
    pub window: Duration,
    pub address_max: u32,
    pub email_max: u32,
}

#[derive(Clone, Copy, Debug)]
pub struct InvitationLimits {
    pub window: Duration,
    pub organization_max: u32,
    pub sender_max: u32,
}

#[derive(Clone, Copy, Debug)]
pub struct OrganizationRefusalLimits {
    pub window: Duration,
    pub max: u32,
}

/// The limits of a re-authentication, and those of asking for its code.
#[derive(Clone, Copy, Debug)]
pub struct ReauthenticationLimits {
    pub window: Duration,
    pub address_max: u32,
    pub account_max: u32,
}

/// The new address is the strict limit: above the account's, one account could never reach it.
#[derive(Clone, Copy, Debug)]
pub struct EmailChangeLimits {
    pub window: Duration,
    pub account_max: u32,
    pub email_max: u32,
}

/// The attempts of an operator at a password or at a second factor (ADR-0116).
#[derive(Clone, Copy, Debug)]
pub struct OperatorLimits {
    pub window: Duration,
    pub attempt_max: u32,
    pub address_max: u32,
}

#[derive(Clone, Debug)]
pub struct OidcSettings {
    /// As written: a provider's tokens repeat it to the character.
    pub issuer: String,
    pub client_id: String,
    pub client_secret: SecretString,
    pub timeout: Duration,
}

#[derive(Clone, Debug)]
pub struct FileStorageSettings {
    /// None: the file routes are unavailable.
    pub location: Option<FileStorageLocation>,
    pub signing_secret: Option<SecretString>,
    pub max_bytes_per_organization: u64,
    pub max_pending_uploads_per_organization: u32,
}

#[derive(Clone, Debug)]
pub enum FileStorageLocation {
    Directory(PathBuf),
    S3Bucket(S3BucketSettings),
}

#[derive(Clone, Debug)]
pub struct S3BucketSettings {
    pub bucket: String,
    /// The origin of the store; none for Amazon's own.
    pub endpoint: Option<String>,
    pub region: String,
    pub access_key_id: String,
    pub secret_access_key: SecretString,
}

/// The people who run the application from the backoffice.
#[derive(Clone, Debug)]
pub struct OperatorSettings {
    /// The origin of the backoffice, never the public one. None: no operator can be invited.
    pub backoffice_url: Option<String>,
    /// The authenticator secret everyone knows, in base32: for development and tests only.
    pub fixed_totp_secret: Option<SecretString>,
    /// Encrypts the operators' authenticator secrets: 32 bytes in base64, never kept with them.
    pub totp_key: Option<SecretString>,
    pub session_idle_lifetime: Duration,
    pub session_absolute_lifetime: Duration,
}

#[derive(Clone, Debug)]
pub struct TelemetrySettings {
    pub log_level: LogLevel,
    pub service_name: String,
    pub traces_sampler: TracesSampler,
    pub traces_sampler_ratio: f64,
    pub endpoint: Option<String>,
    pub traces_endpoint: Option<String>,
    pub metrics_endpoint: Option<String>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LogLevel {
    Debug,
    Info,
    Warning,
    Error,
    Critical,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TracesSampler {
    AlwaysOn,
    AlwaysOff,
    TraceIdRatio,
    ParentBasedAlwaysOn,
    ParentBasedAlwaysOff,
    ParentBasedTraceIdRatio,
}

/// Reads the environment of the process. Call it once, at start.
///
/// # Errors
///
/// The first variable that is set and invalid.
pub fn load_settings() -> Result<Settings, InvalidVariable> {
    // A name that is not UTF-8 cannot be one of ours, so it is skipped.
    let environment = std::env::vars_os()
        .filter_map(|(name, value)| Some((name.into_string().ok()?, value)))
        .collect();
    settings_from(&environment)
}

/// The settings that these variables give.
///
/// # Errors
///
/// The first variable that is set and invalid.
pub fn settings_from(variables: &Variables) -> Result<Settings, InvalidVariable> {
    read_settings(&mut Reader::new(variables), FLAGS)
}

mod read;
#[cfg(test)]
mod tests;
