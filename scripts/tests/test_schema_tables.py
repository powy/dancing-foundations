"""A table declared as a gap leaves a schema with what cannot exist without it (ADR-0125, rule 3)."""

import pytest

from repo_checks.schema_tables import without_tables

FILES = """\
ALTER TABLE ONLY public.files
    ADD CONSTRAINT pk_files PRIMARY KEY (id);

CREATE FUNCTION public.files_keep_state() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN

    RETURN NEW;
END
$$;

CREATE FUNCTION public.purge_files(batch_size integer) RETURNS integer
    LANGUAGE sql
    AS $$ DELETE FROM public.files $$;

CREATE INDEX ix_files_state ON public.files USING btree (state);

CREATE TABLE public.files (
    id uuid NOT NULL
);

CREATE TRIGGER files_keep_state BEFORE UPDATE ON public.files FOR EACH ROW EXECUTE FUNCTION public.files_keep_state();

GRANT SELECT ON TABLE public.files TO app_user;

GRANT UPDATE(state) ON TABLE public.files TO app_user;

REVOKE ALL ON FUNCTION public.purge_files(batch_size integer) FROM PUBLIC;
GRANT ALL ON FUNCTION public.purge_files(batch_size integer) TO app_user;"""
REFERENCE_TO_FILES = """\
ALTER TABLE ONLY public.items
    ADD CONSTRAINT fk_items_file_id_files FOREIGN KEY (file_id) REFERENCES public.files(id);"""
KEPT = """\
ALTER TABLE ONLY public.items
    ADD CONSTRAINT pk_items PRIMARY KEY (id);

CREATE FUNCTION public.touch() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN RETURN NEW; END $$;

CREATE TABLE public.files_archive (
    id uuid NOT NULL
);

CREATE TABLE public.items (
    id uuid NOT NULL,
    file_id uuid
);

CREATE TRIGGER items_touch BEFORE UPDATE ON public.items FOR EACH ROW EXECUTE FUNCTION public.touch();

GRANT SELECT ON TABLE public.files_archive TO app_user;"""


def schema(*parts: str) -> str:
    return "\n\n".join(parts) + "\n"


@pytest.mark.req("CTR-R36")
def test_a_table_goes_with_its_objects_and_nothing_else() -> None:
    whole = schema(FILES, REFERENCE_TO_FILES, KEPT)

    assert without_tables(whole, frozenset({"files"})) == schema(KEPT)


@pytest.mark.req("CTR-R36")
def test_a_function_another_table_runs_stays() -> None:
    shared = (
        "CREATE TRIGGER files_touch BEFORE UPDATE ON public.files"
        " FOR EACH ROW EXECUTE FUNCTION public.touch();"
    )

    assert without_tables(schema(FILES, shared, KEPT), frozenset({"files"})) == schema(KEPT)


@pytest.mark.req("CTR-R36")
def test_a_table_that_names_a_declared_one_is_still_compared() -> None:
    naming = "CREATE TABLE public.uploads (\n    CONSTRAINT ck CHECK (public.files IS NULL)\n);"

    assert without_tables(schema(FILES, naming), frozenset({"files"})) == schema(naming)


@pytest.mark.req("CTR-R36")
def test_nothing_declared_leaves_the_schema_as_it_is() -> None:
    whole = schema(FILES, REFERENCE_TO_FILES, KEPT)

    assert without_tables(whole, frozenset()) == whole
    assert without_tables(whole, frozenset({"accounts"})) == whole


@pytest.mark.req("CTR-R36")
def test_a_function_of_the_same_name_with_other_arguments_stays() -> None:
    overload = """\
CREATE FUNCTION public.purge_files(label text) RETURNS integer
    LANGUAGE sql
    AS $$ SELECT 1 $$;

GRANT ALL ON FUNCTION public.purge_files(label text) TO app_user;"""

    assert without_tables(schema(FILES, overload), frozenset({"files"})) == schema(overload)


@pytest.mark.req("CTR-R36")
def test_a_sequence_goes_with_the_table_that_owns_it() -> None:
    def sequence_of(table: str) -> str:
        return f"""\
ALTER SEQUENCE public.{table}_number_seq OWNED BY public.{table}.number;

CREATE SEQUENCE public.{table}_number_seq
    START WITH 1;

GRANT USAGE ON SEQUENCE public.{table}_number_seq TO app_user;"""

    whole = schema(FILES, sequence_of("files"), KEPT, sequence_of("items"))

    assert without_tables(whole, frozenset({"files"})) == schema(KEPT, sequence_of("items"))


@pytest.mark.req("CTR-R36")
def test_a_comment_after_a_statement_left_out_stays() -> None:
    comment = "COMMENT ON TABLE public.items IS 'What a person keeps';"

    assert without_tables(schema(FILES, comment), frozenset({"files"})) == schema(comment)


@pytest.mark.req("CTR-R36")
def test_a_function_run_by_a_constraint_trigger_of_another_table_stays() -> None:
    declared = (
        "CREATE TRIGGER files_check AFTER INSERT ON public.files"
        " FOR EACH ROW EXECUTE FUNCTION public.check_owner();"
    )
    kept = """\
CREATE CONSTRAINT TRIGGER items_check AFTER INSERT ON public.items FOR EACH ROW EXECUTE FUNCTION public.check_owner();

CREATE FUNCTION public.check_owner() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN RETURN NEW; END $$;"""

    assert without_tables(schema(declared, kept), frozenset({"files"})) == schema(kept)
