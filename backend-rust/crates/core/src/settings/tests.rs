mod rust_r5 {
    use std::ffi::OsString;
    use std::fs;
    use std::os::unix::ffi::OsStringExt;
    use std::path::Path;
    use std::process::Command;
    use std::time::Duration;

    use secrecy::{ExposeSecret, SecretString};

    use crate::settings::{
        EmailProvider, Environment, FileStorageLocation, LogLevel, Settings, TracesSampler,
        load_settings, read_settings, settings_from,
    };
    use crate::variables::{InvalidVariable, Reader, Variables};

    const CONTRACT: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../../contract");

    type Pairs<'a> = &'a [(&'a str, &'a str)];

    fn contract_file(name: &str) -> String {
        fs::read_to_string(Path::new(CONTRACT).join(name)).unwrap()
    }

    fn read(pairs: Pairs) -> Result<Settings, InvalidVariable> {
        let variables: Variables = pairs
            .iter()
            .map(|(name, value)| ((*name).to_owned(), (*value).into()))
            .collect();
        settings_from(&variables)
    }

    fn settings(pairs: Pairs) -> Settings {
        read(pairs).unwrap()
    }

    fn refusal(pairs: Pairs) -> InvalidVariable {
        match read(pairs) {
            Ok(_) => panic!("{pairs:?} was accepted"),
            Err(refusal) => refusal,
        }
    }

    /// The name, type and default of each variable of `contract/settings.md`.
    fn listed_variables() -> Vec<[String; 3]> {
        let text = contract_file("settings.md");
        let (_, section) = text.split_once("\n## Environment variables\n").unwrap();
        let (section, _) = section.split_once("\n## ").unwrap();
        section
            .lines()
            .filter(|line| line.starts_with("| `"))
            .map(|line| {
                let mut cells = line.split('|').skip(1);
                [(); 3].map(|()| cells.next().unwrap().trim().replace('`', ""))
            })
            .collect()
    }

    #[test]
    fn the_variables_read_are_those_of_the_contract_with_their_types_and_defaults() {
        let no_variable = Variables::new();
        let mut reader = Reader::new(&no_variable);
        read_settings(&mut reader, &[]).unwrap();
        let mut read: Vec<_> = reader
            .read
            .iter()
            .map(|row| row.map(str::to_owned))
            .collect();
        let mut listed = listed_variables();

        read.sort();
        listed.sort();
        assert!(listed.len() > 70, "{} variables listed", listed.len());
        assert_eq!(read, listed);
    }

    #[test]
    fn a_process_with_no_configuration_is_a_production_one_with_the_defaults() {
        let settings = settings(&[]);

        assert_eq!(settings.environment, Environment::Production);
        assert_eq!(settings.server.port, 8000);
        assert_eq!(
            settings.database.readiness_timeout,
            Duration::from_millis(1500)
        );
        assert_eq!(
            settings.session.idle_lifetime,
            Duration::from_hours(14 * 24)
        );
        assert!(settings.database.url.is_none());
        assert!(settings.oidc.is_none() && settings.file_storage.location.is_none());
    }

    #[test]
    fn the_settings_of_the_conformance_suite_are_accepted() {
        let text = contract_file("conformance.env");
        let pairs: Vec<_> = text
            .lines()
            .filter_map(|line| line.split_once('='))
            .collect();

        let settings = settings(&pairs);

        assert_eq!(settings.enabled_locales, ["en", "fr"]);
        assert_eq!(settings.rate_limits.sign_in.pair_max, 3);
    }

    /// `set_var` is unsafe code, so the test runs itself again in a process with the variable.
    #[test]
    fn the_environment_of_the_process_is_read() {
        const PORT: &str = "8123";
        if std::env::var("APP_PORT").is_ok_and(|port| port == PORT) {
            assert_eq!(load_settings().unwrap().server.port, 8123);
            return;
        }

        let output = Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "settings::tests::rust_r5::the_environment_of_the_process_is_read",
            ])
            .env_clear()
            .env("APP_PORT", PORT)
            .output()
            .unwrap();

        let text = String::from_utf8_lossy(&output.stdout);
        assert!(output.status.success(), "{text}");
        assert!(text.contains("1 passed"), "{text}");
    }

    /// A value of its own for each variable, so that no field can hold another's.
    const EVERY_VARIABLE: Pairs = &[
        ("APP_ENVIRONMENT", "development"),
        ("APP_APPLICATION_NAME", "Example"),
        ("APP_PUBLIC_URL", "https://app.example.org"),
        ("ENABLED_LOCALES", "fr-CA, en"),
        ("APP_BACKOFFICE_URL", "https://admin.example.org"),
        (
            "APP_OPERATOR_FIXED_TOTP_SECRET",
            "SECRETSECRETSECRETSECRETSECRET23",
        ),
        (
            "APP_OPERATOR_TOTP_KEY",
            "VE9UUCBrZXkgb2YgdGhlIHRlc3RzLCAzMiBieXRlcyE=",
        ),
        ("APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS", "301"),
        ("APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS", "302"),
        ("APP_DATABASE_URL", "secret-1"),
        ("APP_MIGRATION_DATABASE_URL", "secret-2"),
        ("APP_DATABASE_APPLICATION_ROLE", "role"),
        ("APP_DATABASE_POOL_SIZE", "11"),
        ("APP_DATABASE_MAX_OVERFLOW", "12"),
        ("APP_DATABASE_POOL_TIMEOUT_SECONDS", "1.5"),
        ("APP_DATABASE_POOL_RECYCLE_SECONDS", "2"),
        ("APP_READINESS_TIMEOUT_SECONDS", "3"),
        ("APP_HOST", "0.0.0.0"),
        ("APP_PORT", "8001"),
        ("APP_TRUSTED_PROXY_ADDRESSES", "10.0.0.1"),
        ("APP_KEEP_ALIVE_TIMEOUT_SECONDS", "4"),
        ("APP_SHUTDOWN_DRAIN_SECONDS", "6"),
        ("APP_SHUTDOWN_TIMEOUT_SECONDS", "7"),
        ("APP_PLATFORM_GRACE_PERIOD_SECONDS", "14"),
        ("APP_FRONTEND_DIRECTORY", "/web"),
        ("APP_EMAIL_SMTP_HOST", "mail"),
        ("APP_EMAIL_SMTP_PORT", "1026"),
        ("APP_EMAIL_SMTP_TIMEOUT_SECONDS", "8"),
        ("APP_EMAIL_FROM_ADDRESS", "app@example.org"),
        ("APP_EMAIL_PROVIDER", "resend"),
        ("APP_EMAIL_RESEND_API_KEY", "secret-7"),
        ("APP_EMAIL_RESEND_BASE_URL", "https://mail.example.org/v1"),
        ("APP_EMAIL_RESEND_TIMEOUT_SECONDS", "11"),
        (
            "APP_EMAIL_RESEND_WEBHOOK_SECRETS",
            "whsec_c2VjcmV0LTg=, whsec_c2VjcmV0LTk=",
        ),
        ("APP_ARGON2_MEMORY_KIB", "160"),
        ("APP_ARGON2_TIME_COST", "13"),
        ("APP_ARGON2_PARALLELISM", "14"),
        ("APP_ARGON2_MEMORY_BUDGET_MIB", "15"),
        ("APP_ARGON2_PROCESSES", "16"),
        ("APP_SESSION_COOKIE_NAME", "session"),
        ("APP_SESSION_COOKIE_SECURE", "False"),
        ("APP_BEARER_SESSIONS_ENABLED", "True"),
        ("APP_SESSION_ABSOLUTE_LIFETIME_SECONDS", "102"),
        ("APP_SESSION_IDLE_LIFETIME_SECONDS", "101"),
        ("APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS", "118"),
        ("APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS", "117"),
        ("APP_REAUTHENTICATION_MAX_AGE_SECONDS", "103"),
        ("APP_REAUTHENTICATION_CODE_LIFETIME_SECONDS", "115"),
        ("APP_SIGN_UP_LINK_LIFETIME_SECONDS", "104"),
        ("APP_RESET_LINK_LIFETIME_SECONDS", "105"),
        ("APP_EMAIL_CHANGE_LINK_LIFETIME_SECONDS", "106"),
        ("APP_INVITATION_LIFETIME_SECONDS", "107"),
        ("APP_PASSWORD_MINIMUM_LENGTH", "17"),
        ("APP_TERMS_VERSION", "2"),
        ("APP_RATE_LIMIT_SECRET", "secret-3-long-enough"),
        ("APP_RATE_LIMIT_TIMEOUT_SECONDS", "9"),
        ("APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS", "108"),
        ("APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX", "20"),
        ("APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX", "19"),
        ("APP_RATE_LIMIT_SIGN_IN_PAIR_MAX", "18"),
        ("APP_RATE_LIMIT_SIGN_UP_WINDOW_SECONDS", "109"),
        ("APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX", "22"),
        ("APP_RATE_LIMIT_SIGN_UP_EMAIL_MAX", "21"),
        ("APP_RATE_LIMIT_RESET_WINDOW_SECONDS", "110"),
        ("APP_RATE_LIMIT_RESET_ADDRESS_MAX", "24"),
        ("APP_RATE_LIMIT_RESET_EMAIL_MAX", "23"),
        ("APP_RATE_LIMIT_INVITATION_WINDOW_SECONDS", "111"),
        ("APP_RATE_LIMIT_INVITATION_MAX", "25"),
        ("APP_RATE_LIMIT_INVITATION_SENDER_MAX", "26"),
        ("APP_RATE_LIMIT_ORGANIZATION_REFUSAL_WINDOW_SECONDS", "112"),
        ("APP_RATE_LIMIT_ORGANIZATION_REFUSAL_MAX", "27"),
        ("APP_RATE_LIMIT_REAUTHENTICATE_WINDOW_SECONDS", "113"),
        ("APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX", "31"),
        ("APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX", "30"),
        ("APP_RATE_LIMIT_REAUTHENTICATION_CODE_WINDOW_SECONDS", "116"),
        ("APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX", "36"),
        ("APP_RATE_LIMIT_REAUTHENTICATION_CODE_ACCOUNT_MAX", "35"),
        ("APP_RATE_LIMIT_EMAIL_CHANGE_WINDOW_SECONDS", "114"),
        ("APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX", "33"),
        ("APP_RATE_LIMIT_EMAIL_CHANGE_EMAIL_MAX", "32"),
        ("APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS", "901"),
        ("APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX", "4"),
        ("APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX", "37"),
        ("APP_OIDC_ISSUER", "https://Accounts.example.org/main/"),
        ("APP_OIDC_CLIENT_ID", "client"),
        ("APP_OIDC_CLIENT_SECRET", "secret-4"),
        ("APP_OIDC_TIMEOUT_SECONDS", "10"),
        ("APP_STORAGE_DIRECTORY", "/files"),
        ("APP_STORAGE_SIGNING_SECRET", "secret-5-long-enough"),
        ("APP_STORAGE_MAX_BYTES_PER_ORGANIZATION", "6000000000"),
        ("APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION", "34"),
        ("APP_MAX_ORGANIZATIONS_PER_ACCOUNT", "28"),
        ("APP_ITEM_ATTACHMENTS_MAX", "29"),
        ("APP_EXPORT_MAX_SIZE_BYTES", "5000000000"),
        ("APP_LOG_LEVEL", "WARNING"),
        ("OTEL_SERVICE_NAME", "example"),
        ("OTEL_TRACES_SAMPLER", "traceidratio"),
        ("OTEL_TRACES_SAMPLER_ARG", "0.5"),
        ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://all"),
        ("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://traces"),
        ("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "http://metrics"),
    ];
    /// What replaces the folder of files.
    const BUCKET: Pairs = &[
        ("APP_STORAGE_S3_BUCKET", "bucket"),
        ("APP_STORAGE_S3_ENDPOINT", "https://store.example.org"),
        ("APP_STORAGE_S3_REGION", "eu-west-3"),
        ("APP_STORAGE_S3_ACCESS_KEY_ID", "key-id"),
        ("APP_STORAGE_S3_SECRET_ACCESS_KEY", "secret-6"),
    ];

    fn seconds<const N: usize>(numbers: [f64; N]) -> [Duration; N] {
        numbers.map(Duration::from_secs_f64)
    }

    fn exposed(secret: Option<&SecretString>) -> &str {
        secret.unwrap().expose_secret()
    }

    #[test]
    fn a_value_other_than_the_default_is_given_to_every_variable() {
        let given: Vec<_> = [EVERY_VARIABLE, BUCKET].concat();
        let mut names: Vec<_> = given.iter().map(|(name, _)| (*name).to_owned()).collect();
        let listed = listed_variables();
        let mut listed_names: Vec<_> = listed.iter().map(|[name, ..]| name.clone()).collect();

        names.sort();
        listed_names.sort();
        assert_eq!(names, listed_names);
        for [name, _, default] in listed {
            let (_, value) = given.iter().find(|(given, _)| *given == name).unwrap();
            assert_ne!(*value, default, "{name}");
        }
    }

    #[test]
    fn each_text_reaches_its_own_setting() {
        let settings = settings(EVERY_VARIABLE);

        assert_eq!(settings.environment, Environment::Development);
        assert_eq!(settings.application_name, "Example");
        assert_eq!(
            settings.public_url.as_deref(),
            Some("https://app.example.org")
        );
        assert_eq!(settings.enabled_locales, ["fr-CA", "en"]);
        assert_eq!(settings.database.application_role.as_deref(), Some("role"));
        assert_eq!(settings.server.host, "0.0.0.0");
        assert_eq!(settings.server.trusted_proxy_addresses, "10.0.0.1");
        assert_eq!(
            settings.server.frontend_directory.as_deref(),
            Some(Path::new("/web"))
        );
        assert_eq!(settings.email.smtp_host.as_deref(), Some("mail"));
        assert_eq!(settings.email.from_address, "app@example.org");
        assert_eq!(settings.session.cookie_name, "session");
        assert!(!settings.session.cookie_secure);
        assert!(settings.session.bearer_enabled);
        assert_eq!(settings.terms_version, "2");
        let oidc = settings.oidc.as_ref().unwrap();
        assert_eq!(oidc.issuer, "https://Accounts.example.org/main/");
        assert_eq!(oidc.client_id, "client");
        assert!(matches!(
            settings.file_storage.location,
            Some(FileStorageLocation::Directory(folder)) if folder == Path::new("/files")
        ));
        let telemetry = settings.telemetry;
        assert_eq!(telemetry.log_level, LogLevel::Warning);
        assert_eq!(telemetry.service_name, "example");
        assert_eq!(telemetry.traces_sampler, TracesSampler::TraceIdRatio);
        assert_eq!(
            [
                telemetry.endpoint,
                telemetry.traces_endpoint,
                telemetry.metrics_endpoint
            ]
            .map(Option::unwrap),
            ["http://all", "http://traces", "http://metrics"]
        );
    }

    #[test]
    fn each_number_reaches_its_own_setting() {
        let settings = settings(EVERY_VARIABLE);

        let hash = settings.password_hash;
        assert_eq!(
            [
                settings.database.pool_size,
                settings.database.max_overflow,
                hash.time_cost,
                hash.parallelism,
                hash.memory_budget_mib,
                hash.processes,
                settings.password_minimum_length,
            ],
            [11, 12, 13, 14, 15, 16, 17]
        );
        assert_eq!(hash.memory_kib, 160);
        let limits = settings.rate_limits;
        assert_eq!(
            [
                limits.sign_in.pair_max,
                limits.sign_in.email_max,
                limits.sign_in.address_max,
                limits.sign_up.email_max,
                limits.sign_up.address_max,
                limits.password_reset.email_max,
                limits.password_reset.address_max,
                limits.invitation.organization_max,
                limits.invitation.sender_max,
                limits.organization_refusal.max,
                settings.max_organizations_per_account,
                settings.item_attachments_max,
                limits.reauthentication.account_max,
                limits.reauthentication.address_max,
                limits.email_change.email_max,
                limits.email_change.account_max,
                settings.file_storage.max_pending_uploads_per_organization,
                limits.reauthentication_code.account_max,
                limits.reauthentication_code.address_max,
                limits.operator.address_max,
                limits.operator.attempt_max,
            ],
            [
                18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 4
            ]
        );
        assert_eq!(
            [settings.server.port, settings.email.smtp_port],
            [8001, 1026]
        );
        assert_eq!(
            [
                settings.export_max_size_bytes,
                settings.file_storage.max_bytes_per_organization
            ],
            [5_000_000_000, 6_000_000_000]
        );
        assert!((settings.telemetry.traces_sampler_ratio - 0.5).abs() < f64::EPSILON);
    }

    #[test]
    fn each_duration_reaches_its_own_setting() {
        let settings = settings(EVERY_VARIABLE);

        let (database, server) = (settings.database, settings.server);
        assert_eq!(
            [
                database.pool_timeout,
                database.pool_recycle,
                database.readiness_timeout,
                server.keep_alive_timeout,
                server.shutdown_drain,
                server.shutdown_timeout,
                server.platform_grace_period,
                settings.email.smtp_timeout,
                settings.rate_limits.timeout,
                settings.oidc.unwrap().timeout,
            ],
            seconds([1.5, 2.0, 3.0, 4.0, 6.0, 7.0, 14.0, 8.0, 9.0, 10.0])
        );
        let (session, links, limits) = (
            settings.session,
            settings.link_lifetimes,
            settings.rate_limits,
        );
        assert_eq!(
            [
                session.idle_lifetime,
                session.absolute_lifetime,
                session.reauthentication_max_age,
                links.sign_up,
                links.password_reset,
                links.email_change,
                links.invitation,
                limits.sign_in.window,
                limits.sign_up.window,
                limits.password_reset.window,
                limits.invitation.window,
                limits.organization_refusal.window,
                limits.reauthentication.window,
                limits.email_change.window,
                session.reauthentication_code_lifetime,
                limits.reauthentication_code.window,
                limits.operator.window,
                session.bearer_idle_lifetime,
                session.bearer_absolute_lifetime,
            ],
            seconds([
                101.0, 102.0, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0, 110.0, 111.0, 112.0,
                113.0, 114.0, 115.0, 116.0, 901.0, 117.0, 118.0,
            ])
        );
    }

    #[test]
    fn each_secret_reaches_its_own_setting_and_is_not_shown() {
        let mut pairs = EVERY_VARIABLE.to_vec();
        pairs.retain(|(name, _)| *name != "APP_STORAGE_DIRECTORY");
        let settings = settings(&[&pairs, BUCKET].concat());

        assert!(!format!("{settings:?}").contains("secret-"), "{settings:?}");
        let Some(FileStorageLocation::S3Bucket(store)) = settings.file_storage.location else {
            panic!("the store is not the bucket");
        };
        assert_eq!(
            [
                exposed(settings.database.url.as_ref()),
                exposed(settings.database.migration_url.as_ref()),
                exposed(settings.rate_limits.secret.as_ref()),
                settings.oidc.unwrap().client_secret.expose_secret(),
                exposed(settings.file_storage.signing_secret.as_ref()),
                store.secret_access_key.expose_secret(),
            ],
            [
                "secret-1",
                "secret-2",
                "secret-3-long-enough",
                "secret-4",
                "secret-5-long-enough",
                "secret-6"
            ]
        );
        assert_eq!(store.bucket, "bucket");
        assert_eq!(store.endpoint.as_deref(), Some("https://store.example.org"));
        assert_eq!(store.region, "eu-west-3");
        assert_eq!(store.access_key_id, "key-id");
    }

    #[test]
    fn each_setting_of_the_email_provider_reaches_its_own() {
        assert!(matches!(settings(&[]).email.provider, EmailProvider::Smtp));

        let EmailProvider::Resend(resend) = settings(EVERY_VARIABLE).email.provider else {
            panic!("the provider is not Resend");
        };
        assert_eq!(resend.api_key.expose_secret(), "secret-7");
        assert_eq!(resend.base_url, "https://mail.example.org/v1");
        assert_eq!(resend.timeout, Duration::from_secs(11));
    }

    #[test]
    fn the_secrets_of_the_delivery_events_are_read_and_not_shown() {
        assert!(settings(&[]).email.resend_webhook_secrets.is_empty());

        let secrets = settings(EVERY_VARIABLE).email.resend_webhook_secrets;

        let exposed: Vec<_> = secrets.iter().map(ExposeSecret::expose_secret).collect();
        assert_eq!(exposed, ["whsec_c2VjcmV0LTg=", "whsec_c2VjcmV0LTk="]);
        assert!(!format!("{secrets:?}").contains("whsec_"), "{secrets:?}");
    }

    #[test]
    fn each_setting_of_the_operators_reaches_its_own() {
        let operators = settings(EVERY_VARIABLE).operators;

        assert_eq!(
            operators.backoffice_url.as_deref(),
            Some("https://admin.example.org")
        );
        assert_eq!(
            exposed(operators.fixed_totp_secret.as_ref()),
            "SECRETSECRETSECRETSECRETSECRET23"
        );
        assert_eq!(
            exposed(operators.totp_key.as_ref()),
            "VE9UUCBrZXkgb2YgdGhlIHRlc3RzLCAzMiBieXRlcyE="
        );
        assert_eq!(
            [
                operators.session_idle_lifetime,
                operators.session_absolute_lifetime
            ],
            seconds([301.0, 302.0])
        );
        let shown = format!("{operators:?}");
        assert!(
            !shown.contains("SECRET") && !shown.contains("VE9U"),
            "{shown}"
        );
    }

    /// Values each variable refuses alone, beside those the bounds of its type give.
    const REFUSED: &[(&str, &[&str])] = &[
        ("APP_ENVIRONMENT", &["staging", "Production", ""]),
        ("APP_LOG_LEVEL", &["TRACE"]),
        ("APP_PORT", &["true", "8000.5", "", "65536"]),
        ("APP_DATABASE_MAX_OVERFLOW", &["-1"]),
        // The one before the last is above 0, and no time at all once it is a duration.
        (
            "APP_READINESS_TIMEOUT_SECONDS",
            &["-1", "inf", "NaN", "1e-12", "1e300"],
        ),
        ("APP_SHUTDOWN_DRAIN_SECONDS", &["-1"]),
        ("APP_SESSION_COOKIE_SECURE", &["yes", "on", ""]),
        ("APP_PASSWORD_MINIMUM_LENGTH", &["7", "129"]),
        ("APP_RATE_LIMIT_TIMEOUT_SECONDS", &["0.04", "30.1"]),
        ("APP_RATE_LIMIT_SIGN_IN_PAIR_MAX", &["2"]),
        ("APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX", &["2"]),
        ("APP_RATE_LIMIT_OPERATOR_WINDOW_SECONDS", &["899"]),
        ("APP_RATE_LIMIT_OPERATOR_ATTEMPT_MAX", &["2", "6"]),
        ("APP_RATE_LIMIT_OPERATOR_ADDRESS_MAX", &["4"]),
        (
            "APP_STORAGE_MAX_BYTES_PER_ORGANIZATION",
            &["9223372036854775808"],
        ),
        (
            "APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION",
            &["10001"],
        ),
        ("APP_MAX_ORGANIZATIONS_PER_ACCOUNT", &["1001"]),
        ("APP_ITEM_ATTACHMENTS_MAX", &["51"]),
        ("APP_OIDC_TIMEOUT_SECONDS", &["60.1"]),
        ("APP_EMAIL_PROVIDER", &["Resend", ""]),
        ("APP_EMAIL_RESEND_API_KEY", &[""]),
        (
            "APP_EMAIL_RESEND_BASE_URL",
            &["", "mail.example.org", "ftp://mail.example.org"],
        ),
        ("APP_EMAIL_RESEND_TIMEOUT_SECONDS", &["60.1"]),
        (
            "APP_EMAIL_RESEND_WEBHOOK_SECRETS",
            &[
                "",
                " , ",
                "whsec_",
                "c2VjcmV0LTg=",
                "whsec_c2VjcmV0LTg",
                "whsec_c2VjcmV0L!g=",
                "whsec_c2Vj====",
                "whsec_c2VjcmV0LTg=,hide-me",
            ],
        ),
        ("OTEL_TRACES_SAMPLER", &["sometimes"]),
        ("OTEL_TRACES_SAMPLER_ARG", &["1.1", "-0.1", "NaN"]),
        ("APP_HOST", &[""]),
        (
            "APP_BACKOFFICE_URL",
            &["", "admin.example.org", "https://admin.example.org/path"],
        ),
        (
            "APP_OPERATOR_FIXED_TOTP_SECRET",
            &[
                "",
                "SECRETSECRETSECRETSECRETSECRET2",
                "SECRETSECRETSECRETSECRETSECRET21",
                "secretsecretsecretsecretsecret23",
                "SECRETSECRETSECRETSECRETSECRET2=",
            ],
        ),
        (
            "APP_OPERATOR_TOTP_KEY",
            &[
                "",
                "c2VjcmV0LTg=",
                "VE9UUCBrZXkgb2YgdGhlIHRlc3RzLCAzMiBieXRlcyE",
                "VE9UUCBrZXkgb2YgdGhlIHRlc3RzLCAzMiBieXRlc!E=",
            ],
        ),
        (
            "APP_OPERATOR_SESSION_IDLE_LIFETIME_SECONDS",
            &["299", "1801"],
        ),
        (
            "APP_OPERATOR_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            &["299", "43201"],
        ),
        ("APP_TERMS_VERSION", &["", "2 beta"]),
        ("APP_RATE_LIMIT_SECRET", &["fifteen-letters"]),
        ("APP_STORAGE_SIGNING_SECRET", &["fifteen-letters"]),
        (
            "ENABLED_LOCALES",
            &["", "en,,fr", "en,en", "english", "fr-", "EN"],
        ),
        (
            "APP_PUBLIC_URL",
            &[
                "app.example.org",
                "ftp://app.example.org",
                "https:app.example.org",
                "https://app.example.org/path",
                "https://app.example.org?a=b",
                "https://app.example.org#a",
                "https://name:word@app.example.org",
                "https://example.org/tenant/..",
                "https://example.org/%2e%2e",
                "https:///example.org",
            ],
        ),
        (
            "APP_OIDC_ISSUER",
            &[
                "https://example.org?a=b",
                " https://example.org",
                "https:///example.org",
            ],
        ),
        ("APP_OIDC_CLIENT_ID", &[""]),
        ("APP_APPLICATION_NAME", &[""]),
        (
            "APP_STORAGE_S3_ENDPOINT",
            &[
                "https://store.example.org/path",
                "https://store.example.org?a=b",
                "https://store.example.org#a",
                "https://name:word@store.example.org",
                "https://example.org/tenant/..",
                "https://example.org/%2e%2e",
                "https:///example.org",
            ],
        ),
        ("APP_STORAGE_S3_SECRET_ACCESS_KEY", &[""]),
        ("APP_SESSION_COOKIE_NAME", &["", "a;b"]),
    ];

    #[test]
    fn a_value_outside_the_contract_is_refused_by_the_name_of_its_variable() {
        for (name, values) in REFUSED {
            for value in *values {
                assert_eq!(refusal(&[(name, value)]).name, *name, "{value:?}");
            }
        }
        let too_long = "n".repeat(101);
        assert_eq!(
            refusal(&[("APP_APPLICATION_NAME", &too_long)]).name,
            "APP_APPLICATION_NAME"
        );
    }

    #[test]
    fn a_number_out_of_the_bounds_of_its_kind_is_refused() {
        for [name, kind, _] in listed_variables() {
            let may_be_zero = [
                "APP_DATABASE_MAX_OVERFLOW",
                "APP_SHUTDOWN_DRAIN_SECONDS",
                "OTEL_TRACES_SAMPLER_ARG",
            ];
            let is_number = kind == "integer" || kind == "number";
            if is_number && !may_be_zero.contains(&name.as_str()) {
                assert_eq!(refusal(&[(&name, "0")]).name, name);
            }
            if name.starts_with("APP_RATE_LIMIT_") && name.ends_with("_WINDOW_SECONDS") {
                assert_eq!(refusal(&[(&name, "86401")]).name, name);
            }
            if name.starts_with("APP_RATE_LIMIT_") && name.ends_with("_MAX") {
                assert_eq!(refusal(&[(&name, "10001")]).name, name);
            }
        }
    }

    #[test]
    fn the_ends_of_the_bounds_are_accepted() {
        let hundred_characters = "é".repeat(100);
        let accepted: &[Pairs] = &[
            &[("APP_PASSWORD_MINIMUM_LENGTH", "8")],
            &[("APP_PASSWORD_MINIMUM_LENGTH", "128")],
            &[("APP_RATE_LIMIT_TIMEOUT_SECONDS", "0.05")],
            &[("APP_RATE_LIMIT_TIMEOUT_SECONDS", "30")],
            &[("APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS", "1")],
            &[("APP_RATE_LIMIT_SIGN_IN_WINDOW_SECONDS", "86400")],
            &[("APP_RATE_LIMIT_INVITATION_MAX", "10000")],
            &[("APP_RATE_LIMIT_SIGN_IN_PAIR_MAX", "3")],
            &[("APP_RATE_LIMIT_REAUTHENTICATE_ACCOUNT_MAX", "3")],
            &[("APP_STORAGE_MAX_PENDING_UPLOADS_PER_ORGANIZATION", "10000")],
            &[("APP_MAX_ORGANIZATIONS_PER_ACCOUNT", "1")],
            &[("APP_MAX_ORGANIZATIONS_PER_ACCOUNT", "1000")],
            &[("APP_ITEM_ATTACHMENTS_MAX", "1")],
            &[("APP_ITEM_ATTACHMENTS_MAX", "50")],
            &[("APP_OIDC_TIMEOUT_SECONDS", "60")],
            &[("APP_EMAIL_RESEND_TIMEOUT_SECONDS", "60")],
            &[("APP_EMAIL_RESEND_WEBHOOK_SECRETS", "whsec_c2VjcmV0LTg=,")],
            &[("OTEL_TRACES_SAMPLER_ARG", "0")],
            &[("OTEL_TRACES_SAMPLER_ARG", "1")],
            &[("APP_SHUTDOWN_DRAIN_SECONDS", "0")],
            &[("APP_DATABASE_MAX_OVERFLOW", "0")],
            &[("APP_PLATFORM_GRACE_PERIOD_SECONDS", "21")],
            &[
                ("APP_ARGON2_MEMORY_KIB", "16"),
                ("APP_ARGON2_PARALLELISM", "2"),
            ],
            &[("APP_RATE_LIMIT_SECRET", "sixteen-letters-")],
            &[("APP_APPLICATION_NAME", &hundred_characters)],
        ];
        for pairs in accepted {
            assert!(read(pairs).is_ok(), "{pairs:?}: {}", refusal(pairs));
        }
    }

    /// Variables that do not go together, and the one the refusal names.
    #[test]
    fn values_that_contradict_each_other_are_refused() {
        let public_url = ("APP_PUBLIC_URL", "https://app.example.org");
        let issuer = ("APP_OIDC_ISSUER", "https://accounts.example.org");
        let client = ("APP_OIDC_CLIENT_ID", "client");
        let client_secret = ("APP_OIDC_CLIENT_SECRET", "secret");
        let bucket = ("APP_STORAGE_S3_BUCKET", "files");
        let key_id = ("APP_STORAGE_S3_ACCESS_KEY_ID", "id");
        let key = ("APP_STORAGE_S3_SECRET_ACCESS_KEY", "key");
        let development = ("APP_ENVIRONMENT", "development");
        let cases: &[(Pairs, &str)] = &[
            (
                &[development, ("APP_SESSION_COOKIE_SECURE", "false")],
                "APP_SESSION_COOKIE_SECURE",
            ),
            (
                &[("APP_SESSION_IDLE_LIFETIME_SECONDS", "7776001")],
                "APP_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            ),
            (
                &[("APP_BEARER_SESSION_IDLE_LIFETIME_SECONDS", "31536001")],
                "APP_BEARER_SESSION_ABSOLUTE_LIFETIME_SECONDS",
            ),
            (
                &[
                    ("APP_ARGON2_MEMORY_KIB", "15"),
                    ("APP_ARGON2_PARALLELISM", "2"),
                ],
                "APP_ARGON2_MEMORY_KIB",
            ),
            (
                &[("APP_PLATFORM_GRACE_PERIOD_SECONDS", "20")],
                "APP_PLATFORM_GRACE_PERIOD_SECONDS",
            ),
            (
                &[("APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX", "4")],
                "APP_RATE_LIMIT_SIGN_IN_EMAIL_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX", "9")],
                "APP_RATE_LIMIT_SIGN_IN_ADDRESS_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX", "2")],
                "APP_RATE_LIMIT_SIGN_UP_ADDRESS_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_RESET_ADDRESS_MAX", "2")],
                "APP_RATE_LIMIT_RESET_ADDRESS_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX", "4")],
                "APP_RATE_LIMIT_REAUTHENTICATE_ADDRESS_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX", "4")],
                "APP_RATE_LIMIT_REAUTHENTICATION_CODE_ADDRESS_MAX",
            ),
            (
                &[("APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX", "2")],
                "APP_RATE_LIMIT_EMAIL_CHANGE_ACCOUNT_MAX",
            ),
            (
                &[("APP_EMAIL_PROVIDER", "resend")],
                "APP_EMAIL_RESEND_API_KEY",
            ),
            (&[public_url, client, client_secret], "APP_OIDC_ISSUER"),
            (&[public_url, issuer, client_secret], "APP_OIDC_CLIENT_ID"),
            (&[public_url, issuer, client], "APP_OIDC_CLIENT_SECRET"),
            (&[issuer, client, client_secret], "APP_PUBLIC_URL"),
            (&[key_id], "APP_STORAGE_S3_BUCKET"),
            (&[key], "APP_STORAGE_S3_BUCKET"),
            (
                &[("APP_STORAGE_S3_REGION", "us-east-1")],
                "APP_STORAGE_S3_BUCKET",
            ),
            (
                &[("APP_STORAGE_S3_ENDPOINT", "https://store.example.org")],
                "APP_STORAGE_S3_BUCKET",
            ),
            (&[bucket, key], "APP_STORAGE_S3_ACCESS_KEY_ID"),
            (&[bucket, key_id], "APP_STORAGE_S3_SECRET_ACCESS_KEY"),
            (
                &[bucket, key_id, key, ("APP_STORAGE_DIRECTORY", "/files")],
                "APP_STORAGE_DIRECTORY",
            ),
        ];
        for (pairs, name) in cases {
            assert_eq!(refusal(pairs).name, *name, "{pairs:?}");
        }
    }

    #[test]
    fn a_refusal_says_the_rule_and_never_the_value() {
        let texts = [
            ("APP_RATE_LIMIT_SECRET", "hide-me"),
            ("APP_STORAGE_SIGNING_SECRET", "hide-me"),
            ("APP_OIDC_ISSUER", "hide-me"),
            ("APP_EMAIL_RESEND_BASE_URL", "hide-me"),
            ("APP_EMAIL_RESEND_WEBHOOK_SECRETS", "hide-me"),
            ("APP_STORAGE_S3_ENDPOINT", "hide-me"),
            ("APP_PUBLIC_URL", "https://name:hide-me@app.example.org"),
            (
                "APP_BACKOFFICE_URL",
                "https://name:hide-me@admin.example.org",
            ),
            ("APP_OPERATOR_FIXED_TOTP_SECRET", "hide-me"),
            ("APP_OPERATOR_TOTP_KEY", "hide-me"),
            ("APP_SESSION_COOKIE_NAME", "hide;me"),
            ("APP_TERMS_VERSION", "hide me"),
        ];
        let listed = listed_variables();
        let others = listed
            .iter()
            .filter(|[_, kind, _]| !matches!(kind.as_str(), "text" | "path" | "url"))
            .map(|[name, ..]| (name.as_str(), "hide-me"));
        for (name, value) in texts.into_iter().chain(others) {
            let refusal = refusal(&[(name, value)]);

            assert!(
                refusal.to_string().starts_with(&format!("{name} must ")),
                "{refusal}"
            );
            assert!(
                !format!("{refusal} {refusal:?}").contains("hide"),
                "{refusal:?}"
            );
        }
        assert_eq!(
            refusal(&[("APP_PASSWORD_MINIMUM_LENGTH", "7")]).to_string(),
            "APP_PASSWORD_MINIMUM_LENGTH must be a whole number from 8 to 128"
        );
    }

    #[test]
    fn a_value_that_is_not_text_is_refused_and_not_repaired() {
        let secret = OsString::from_vec(b"a-long-enough-secret-\xff".to_vec());
        let variables = Variables::from([("APP_RATE_LIMIT_SECRET".to_owned(), secret)]);

        let refusal = settings_from(&variables).unwrap_err();

        assert_eq!(
            refusal.to_string(),
            "APP_RATE_LIMIT_SECRET must be UTF-8 text"
        );
    }

    /// The address of the links, and of the store, is what a browser calls an origin.
    #[test]
    fn an_origin_is_written_in_one_way() {
        for (written, origin) in [
            ("HTTPS://App.Example.org/", "https://app.example.org"),
            ("https://app.example.org:443", "https://app.example.org"),
            ("http://127.0.0.1:8333/", "http://127.0.0.1:8333"),
        ] {
            let settings = settings(&[
                ("APP_ENVIRONMENT", "development"),
                ("APP_PUBLIC_URL", written),
            ]);

            assert_eq!(settings.public_url.as_deref(), Some(origin));
        }
    }

    /// The rule of the OpenTelemetry specification, for its own variables only.
    #[test]
    fn an_empty_variable_of_opentelemetry_is_unset_and_a_sampler_ignores_case() {
        let telemetry = settings(&[
            ("OTEL_TRACES_SAMPLER", " ParentBased_TraceIdRatio "),
            ("OTEL_TRACES_SAMPLER_ARG", ""),
            ("OTEL_SERVICE_NAME", ""),
            ("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
        ])
        .telemetry;

        assert_eq!(
            telemetry.traces_sampler,
            TracesSampler::ParentBasedTraceIdRatio
        );
        assert!((telemetry.traces_sampler_ratio - 1.0).abs() < f64::EPSILON);
        assert_eq!(telemetry.service_name, "app");
        assert_eq!(telemetry.endpoint, None);
    }
}

mod rust_r26 {
    use crate::flags::FlagDefinition;
    use crate::settings::read_settings;
    use crate::variables::{InvalidVariable, Reader, Variables};

    const UNFINISHED: FlagDefinition = FlagDefinition {
        name: "unfinished_report",
        description: "A report page still being built.",
        reference: "docs/specs/EXAMPLE-report.md",
        on_by_default: false,
        for_frontend: false,
    };

    fn is_on(pairs: &[(&str, &str)]) -> Result<bool, InvalidVariable> {
        let variables: Variables = pairs
            .iter()
            .map(|(name, value)| ((*name).to_owned(), (*value).into()))
            .collect();
        read_settings(&mut Reader::new(&variables), &[UNFINISHED])
            .map(|settings| settings.flags.is_enabled(&UNFINISHED))
    }

    #[test]
    fn an_unfinished_feature_is_on_in_the_test_environment_only() {
        assert_eq!(is_on(&[]), Ok(false));
        assert_eq!(is_on(&[("APP_ENVIRONMENT", "development")]), Ok(false));
        assert_eq!(is_on(&[("APP_ENVIRONMENT", "test")]), Ok(true));
    }

    #[test]
    fn the_variable_of_a_flag_is_read_with_the_settings() {
        assert_eq!(is_on(&[("FLAG_UNFINISHED_REPORT", "true")]), Ok(true));

        let refusal = is_on(&[("FLAG_UNFINISHED_REPORT", "maybe")]).unwrap_err();
        assert_eq!(refusal.name, "FLAG_UNFINISHED_REPORT");
    }
}
