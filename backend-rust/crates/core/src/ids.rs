//! The one place that makes identifiers (ADR-0084).

use uuid::Uuid;

/// A version 7 identifier: it encodes roughly when it was made, which keeps indexes compact. Those
/// of one process follow each other; no business order may be drawn from it (ADR-0084).
#[must_use]
pub fn new_id() -> Uuid {
    Uuid::now_v7()
}

/// A version 4 identifier, for a table whose identifiers must not encode a time.
#[must_use]
pub fn new_random_id() -> Uuid {
    Uuid::new_v4()
}

#[cfg(test)]
mod tests {
    use super::{new_id, new_random_id};

    #[test]
    fn an_identifier_is_of_version_7_and_follows_the_one_made_before() {
        let identifiers: Vec<_> = (0..1_000).map(|_| new_id()).collect();

        assert!(identifiers.iter().all(|id| id.get_version_num() == 7));
        assert!(identifiers.windows(2).all(|pair| pair[0] < pair[1]));
    }

    #[test]
    fn a_random_identifier_is_of_version_4_and_never_the_same() {
        let (first, second) = (new_random_id(), new_random_id());

        assert_eq!(first.get_version_num(), 4);
        assert_ne!(first, second);
    }
}
