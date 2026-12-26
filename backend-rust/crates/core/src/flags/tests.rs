//! No flag need be declared: those used here exist in these tests only.

mod rust_r26 {
    use crate::flags::{EnabledFlags, FLAGS, FlagDefinition, UnsetFlags, enabled_flags};
    use crate::variables::{InvalidVariable, Variables};

    const UNFINISHED: FlagDefinition = FlagDefinition {
        name: "unfinished_report",
        description: "A report page still being built.",
        reference: "docs/specs/EXAMPLE-report.md",
        on_by_default: false,
        for_frontend: false,
    };
    const RELEASED: FlagDefinition = FlagDefinition {
        name: "released_report",
        on_by_default: true,
        ..UNFINISHED
    };
    const BOTH: &[FlagDefinition] = &[UNFINISHED, RELEASED];

    fn read(
        variables: &[(&str, &str)],
        unset_flags: UnsetFlags,
    ) -> Result<EnabledFlags, InvalidVariable> {
        let variables: Variables = variables
            .iter()
            .map(|(name, value)| ((*name).to_owned(), (*value).into()))
            .collect();
        enabled_flags(BOTH, &variables, unset_flags)
    }

    /// Whether the unfinished flag, then the released one, is on.
    fn states(variables: &[(&str, &str)], unset_flags: UnsetFlags) -> (bool, bool) {
        let enabled = read(variables, unset_flags).unwrap();
        (
            enabled.is_enabled(&UNFINISHED),
            enabled.is_enabled(&RELEASED),
        )
    }

    #[test]
    fn a_flag_with_no_variable_takes_its_default() {
        assert_eq!(states(&[], UnsetFlags::TakeTheirDefault), (false, true));
    }

    #[test]
    fn a_flag_with_no_variable_is_on_in_the_tests() {
        assert_eq!(states(&[], UnsetFlags::AreOn), (true, true));
    }

    #[test]
    fn the_variable_of_a_flag_decides_before_anything_else() {
        for (on, off) in [
            ("true", "false"),
            ("1", "0"),
            ("TRUE", "False"),
            (" true ", " 0 "),
        ] {
            let variables = [
                ("FLAG_UNFINISHED_REPORT", on),
                ("FLAG_RELEASED_REPORT", off),
            ];
            for unset_flags in [UnsetFlags::TakeTheirDefault, UnsetFlags::AreOn] {
                assert_eq!(
                    states(&variables, unset_flags),
                    (true, false),
                    "{on:?} {off:?}"
                );
            }
        }
    }

    #[test]
    fn another_word_is_refused_by_the_name_of_the_variable_and_not_shown() {
        for word in ["yes", "on", "", "maybe-this-one"] {
            let refusal = read(
                &[("FLAG_UNFINISHED_REPORT", word)],
                UnsetFlags::TakeTheirDefault,
            )
            .unwrap_err();

            assert_eq!(
                refusal.to_string(),
                "FLAG_UNFINISHED_REPORT must be true, false, 1 or 0"
            );
        }
    }

    #[test]
    fn a_variable_that_names_no_declared_flag_is_ignored() {
        let variables = [("FLAG_REMOVED_LAST_MONTH", "maybe")];

        assert_eq!(
            states(&variables, UnsetFlags::TakeTheirDefault),
            (false, true)
        );
    }

    fn is_snake_case(name: &str) -> bool {
        name.starts_with(|first: char| first.is_ascii_lowercase())
            && name.split('_').all(|word| {
                !word.is_empty()
                    && word
                        .chars()
                        .all(|letter| matches!(letter, 'a'..='z' | '0'..='9'))
            })
    }

    #[test]
    fn a_declared_flag_is_named_in_snake_case_and_explained() {
        for name in ["", "Report", "two-words", "_leading", "trailing_", "a__b"] {
            assert!(!is_snake_case(name), "{name:?}");
        }
        assert!(is_snake_case(UNFINISHED.name));

        for flag in FLAGS {
            assert!(is_snake_case(flag.name), "{}", flag.name);
            assert!(!flag.description.trim().is_empty() && !flag.reference.trim().is_empty());
        }
    }
}
