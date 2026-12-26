//! The connections to the database (ADR-0172).

use opentelemetry::KeyValue;
use opentelemetry::metrics::Meter;
use secrecy::ExposeSecret;
use sqlx::PgPool;
use sqlx::postgres::{PgConnectOptions, PgPoolOptions, PgSslMode};
use url::Url;

use crate::settings::DatabaseSettings;
use crate::variables::InvalidVariable;

const ADDRESS_VARIABLE: &str = "APP_DATABASE_URL";

/// The pool of the application role. It opens no connection until one is asked for. Every one of
/// them is in UTC, which `SQLx` asks for by itself (ADR-0063).
///
/// The connections over `APP_DATABASE_POOL_SIZE` are closed after `SQLx`'s ten idle minutes, not
/// as soon as they are given back, as `contract/settings.md` asks.
///
/// # Errors
///
/// `APP_DATABASE_URL` is not set, or is not the address of a `PostgreSQL` database.
pub fn create_pool(settings: &DatabaseSettings) -> Result<PgPool, InvalidVariable> {
    let address = settings
        .url
        .as_ref()
        .ok_or_else(|| InvalidVariable::new(ADDRESS_VARIABLE, "be set to serve requests"))?;
    let connection = connect_options(address.expose_secret())
        .map_err(|rule| InvalidVariable::new(ADDRESS_VARIABLE, rule))?;
    Ok(PgPoolOptions::new()
        .max_connections(settings.pool_size.saturating_add(settings.max_overflow))
        .acquire_timeout(settings.pool_timeout)
        .max_lifetime(settings.pool_recycle)
        .connect_lazy_with(connection))
}

/// Measures how many connections of the pool are used and how many are idle (ADR-0050).
pub fn measure_pool(meter: &Meter, pool: &PgPool) {
    let pool = pool.clone();
    let attributes = |state| {
        [
            KeyValue::new("db.client.connection.pool.name", "app"),
            KeyValue::new("db.client.connection.state", state),
        ]
    };
    meter
        .i64_observable_up_down_counter("db.client.connection.count")
        .with_unit("{connection}")
        .with_description("Connections of the pool, by state.")
        .with_callback(move |observer| {
            let open = i64::from(pool.size());
            // Read apart from the first: it may be the larger for an instant.
            let idle = i64::try_from(pool.num_idle()).map_or(open, |idle| idle.min(open));
            observer.observe(idle, &attributes("idle"));
            observer.observe(open - idle, &attributes("used"));
        })
        .build();
}

/// The parameters of an address that `SQLx` reads, by their usual names, beside `options[…]`. It ignores any other, a
/// protection the operator asked for included, and logs its value.
const PARAMETERS: &[&str] = &[
    "application_name",
    "dbname",
    "host",
    "hostaddr",
    "options",
    "password",
    "port",
    "sslcert",
    "sslkey",
    "sslmode",
    ROOT_CERTIFICATE,
    "statement-cache-capacity",
    "user",
];
const ROOT_CERTIFICATE: &str = "sslrootcert";

/// The address may name the driver of another backend (`postgresql+psycopg://`), which every
/// backend is given alike. A refusal is the rule only, never what is wrong: an address holds a
/// password.
fn connect_options(address: &str) -> Result<PgConnectOptions, &'static str> {
    let address = postgresql_address(address).ok_or(NOT_AN_ADDRESS)?;
    let is_read = |name: &str| {
        PARAMETERS.contains(&name) || (name.starts_with("options[") && name.ends_with(']'))
    };
    if !address.query_pairs().all(|(name, _)| is_read(&name)) {
        return Err("have only parameters that SQLx reads");
    }
    let options: PgConnectOptions = address.as_str().parse().map_err(|_| NOT_AN_ADDRESS)?;
    // As libpq does for the reference backend: with a root certificate, `require` verifies the
    // server's. SQLx would accept any.
    let has_root_certificate = address
        .query_pairs()
        .any(|(name, _)| name == ROOT_CERTIFICATE);
    if has_root_certificate && matches!(options.get_ssl_mode(), PgSslMode::Require) {
        return Ok(options.ssl_mode(PgSslMode::VerifyCa));
    }
    Ok(options)
}

const NOT_AN_ADDRESS: &str = "be the address of a PostgreSQL database";

fn postgresql_address(address: &str) -> Option<Url> {
    let (scheme, rest) = address.split_once("://")?;
    let database = scheme
        .split_once('+')
        .map_or(scheme, |(name, _driver)| name);
    if !matches!(database, "postgresql" | "postgres") {
        return None;
    }
    Url::parse(&format!("{database}://{rest}")).ok()
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use sqlx::postgres::PgSslMode;

    use super::create_pool;
    use crate::settings::settings_from;
    use crate::variables::Variables;

    fn variables(values: &[(&str, &str)]) -> Variables {
        values
            .iter()
            .map(|(name, value)| ((*name).to_owned(), (*value).into()))
            .collect()
    }

    fn refusal(values: &[(&str, &str)]) -> String {
        let settings = settings_from(&variables(values)).unwrap();
        create_pool(&settings.database).unwrap_err().to_string()
    }

    #[tokio::test]
    async fn the_pool_has_the_address_and_the_limits_of_the_settings() {
        // The address names a driver, as the reference backend writes it.
        for scheme in ["postgresql+psycopg", "postgresql", "postgres"] {
            let address = format!("{scheme}://app%20user:a%40b@database.example:5444/shop");
            let settings = settings_from(&variables(&[
                ("APP_DATABASE_URL", &address),
                ("APP_DATABASE_POOL_SIZE", "3"),
                ("APP_DATABASE_MAX_OVERFLOW", "4"),
                ("APP_DATABASE_POOL_TIMEOUT_SECONDS", "2.5"),
                ("APP_DATABASE_POOL_RECYCLE_SECONDS", "60"),
            ]))
            .unwrap();

            let pool = create_pool(&settings.database).unwrap();

            let connection = pool.connect_options();
            assert_eq!(connection.get_host(), "database.example");
            assert_eq!(connection.get_port(), 5444);
            assert_eq!(connection.get_username(), "app user");
            assert_eq!(connection.get_database(), Some("shop"));
            assert_eq!(pool.options().get_max_connections(), 7);
            assert_eq!(
                pool.options().get_acquire_timeout(),
                Duration::from_millis(2500)
            );
            assert_eq!(
                pool.options().get_max_lifetime(),
                Some(Duration::from_secs(60))
            );
        }
    }

    #[test]
    fn an_unusable_address_is_refused_by_its_name_only() {
        assert_eq!(
            refusal(&[]),
            "APP_DATABASE_URL must be set to serve requests"
        );
        for address in [
            "not-an-address",
            "mysql://user:hunter2@database.example/shop",
            "postgresql://user:hunter2@database.example:port/shop",
            "postgresql://user:hunter2@database.example/shop?sslmode=hunter2",
        ] {
            assert_eq!(
                refusal(&[("APP_DATABASE_URL", address)]),
                "APP_DATABASE_URL must be the address of a PostgreSQL database",
                "{address}"
            );
        }
    }

    #[test]
    fn a_parameter_that_would_be_ignored_is_refused_without_its_value() {
        for parameter in [
            "sslpassword=hunter2",
            "channel_binding=require",
            "sslcrl=hunter2",
            "options[hunter2=1",
        ] {
            let address = format!("postgresql://user@database.example/shop?{parameter}");
            assert_eq!(
                refusal(&[("APP_DATABASE_URL", &address)]),
                "APP_DATABASE_URL must have only parameters that SQLx reads",
                "{parameter}"
            );
        }
    }

    #[tokio::test]
    async fn a_root_certificate_is_used_as_the_reference_backend_uses_it() {
        for (parameters, expected) in [
            ("sslmode=require&sslrootcert=/x", PgSslMode::VerifyCa),
            ("sslrootcert=/x&sslmode=require", PgSslMode::VerifyCa),
            ("sslmode=verify-full&sslrootcert=/x", PgSslMode::VerifyFull),
            ("sslmode=require", PgSslMode::Require),
        ] {
            let address = format!("postgresql://user@database.example/shop?{parameters}");
            let settings = settings_from(&variables(&[("APP_DATABASE_URL", &address)])).unwrap();

            let pool = create_pool(&settings.database).unwrap();

            let mode = pool.connect_options().get_ssl_mode();
            assert_eq!(format!("{mode:?}"), format!("{expected:?}"), "{parameters}");
        }
    }
}
