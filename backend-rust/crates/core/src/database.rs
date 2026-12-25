//! The connections to the database (ADR-0172).

use secrecy::ExposeSecret;
use sqlx::PgPool;
use sqlx::postgres::{PgConnectOptions, PgPoolOptions};

use crate::settings::DatabaseSettings;
use crate::variables::InvalidVariable;

const ADDRESS_VARIABLE: &str = "APP_DATABASE_URL";

/// The pool of the application role. It opens no connection until one is asked for. Every one of
/// them is in UTC, which `SQLx` asks for by itself (ADR-0063).
///
/// # Errors
///
/// `APP_DATABASE_URL` is not set, or is not the address of a `PostgreSQL` database.
pub fn create_pool(settings: &DatabaseSettings) -> Result<PgPool, InvalidVariable> {
    let address = settings
        .url
        .as_ref()
        .ok_or_else(|| InvalidVariable::new(ADDRESS_VARIABLE, "be set to serve requests"))?;
    let connection = connect_options(address.expose_secret()).ok_or_else(|| {
        InvalidVariable::new(ADDRESS_VARIABLE, "be the address of a PostgreSQL database")
    })?;
    Ok(PgPoolOptions::new()
        .max_connections(settings.pool_size.saturating_add(settings.max_overflow))
        .acquire_timeout(settings.pool_timeout)
        .max_lifetime(settings.pool_recycle)
        .connect_lazy_with(connection))
}

/// The address may name the driver of another backend (`postgresql+psycopg://`), which every
/// backend is given alike. What is wrong with an address is not said: it holds a password.
fn connect_options(address: &str) -> Option<PgConnectOptions> {
    let (scheme, rest) = address.split_once("://")?;
    let database = scheme
        .split_once('+')
        .map_or(scheme, |(name, _driver)| name);
    if !matches!(database, "postgresql" | "postgres") {
        return None;
    }
    format!("{database}://{rest}").parse().ok()
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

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
}
