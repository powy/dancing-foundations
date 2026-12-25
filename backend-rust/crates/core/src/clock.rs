//! The one place that reads the clock (ADR-0178). Call `utc_now` at the edge (a route, a task)
//! and pass the value down as an argument.

use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

/// The start of a duration: a clock that never goes back, and says no date.
pub(crate) fn monotonic_now() -> Instant {
    Instant::now()
}

/// The current instant, cut to the microsecond: `PostgreSQL` keeps no more, so a value read back
/// from the database equals the one that was written (ADR-0172).
///
/// RUST-Q15: it is the standard library's type until the date library is chosen.
#[must_use]
pub fn utc_now() -> SystemTime {
    let now = SystemTime::now();
    match now.duration_since(UNIX_EPOCH) {
        Ok(elapsed) => now - Duration::from_nanos((elapsed.subsec_nanos() % 1_000).into()),
        Err(_before_1970) => now,
    }
}

#[cfg(test)]
mod tests {
    use std::time::{Duration, SystemTime, UNIX_EPOCH};

    use super::utc_now;

    #[test]
    fn the_instant_is_now_with_nothing_below_the_microsecond() {
        let before = SystemTime::now();
        let instants: Vec<_> = (0..50).map(|_| utc_now()).collect();
        let after = SystemTime::now();

        for instant in instants {
            // The cut may place an instant up to one microsecond before the first reading.
            assert!(instant > before - Duration::from_micros(1));
            assert!(instant <= after);
            let elapsed = instant.duration_since(UNIX_EPOCH).unwrap();
            assert_eq!(elapsed.subsec_nanos() % 1_000, 0);
        }
    }
}
