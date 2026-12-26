"""The schema snapshot: its normalization, its exclusion file, and the committed files (CTR-R17, R18).

The generation itself needs the test server and runs in the `database` job (`mise run
check:schema`); what is decided here is pure.
"""

from pathlib import Path

import pytest

from repo_checks.schema_snapshot import (
    FASTAPI,
    SNAPSHOT,
    exclusion_problems,
    leaked_private_objects,
    normalize,
    owner_url,
    parse_exclusions,
    read_environment_defaults,
    snapshot_from_dump,
    unused_exclusions,
)

REPOSITORY = Path(__file__).resolve().parents[2]

DUMP = """\
--
-- PostgreSQL database dump
--

\\restrict abc123

-- Dumped from database version 18.7

SET statement_timeout = 0;

--
-- Name: procrastinate_jobs; Type: TABLE; Schema: public; Owner: app_owner
--

CREATE TABLE public.procrastinate_jobs (
    id bigint NOT NULL
);


ALTER TABLE public.procrastinate_jobs OWNER TO app_owner;

--
-- Name: procrastinate_fetch_job_v2(character varying[], bigint); Type: FUNCTION; Schema: public; Owner: app_owner
--

CREATE FUNCTION public.procrastinate_fetch_job_v2(queues character varying[], id bigint) RETURNS void
    LANGUAGE sql
    AS $$ -- a comment of the body stays
SELECT 1 $$;


--
-- Name: items; Type: TABLE; Schema: public; Owner: app_owner
--

CREATE TABLE public.items (
    id uuid NOT NULL
);


ALTER TABLE public.items OWNER TO app_owner;

--
-- Name: items pk_items; Type: CONSTRAINT; Schema: public; Owner: app_owner
--

ALTER TABLE ONLY public.items
    ADD CONSTRAINT pk_items PRIMARY KEY (id);


--
-- Name: procrastinate_jobs procrastinate_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: app_owner
--

ALTER TABLE ONLY public.procrastinate_jobs
    ADD CONSTRAINT procrastinate_jobs_pkey PRIMARY KEY (id);


--
-- Name: TABLE items; Type: ACL; Schema: public; Owner: app_owner
--

GRANT SELECT ON TABLE public.items TO app_user;


--
-- PostgreSQL database dump complete
--

\\unrestrict abc123
"""
EXCLUDED = frozenset({"procrastinate_jobs", "procrastinate_fetch_job_v2"})


@pytest.mark.req("CTR-R17")
def test_the_normalized_dump_keeps_the_public_objects_sorted_without_comments_or_owners() -> None:
    assert normalize(DUMP, EXCLUDED) == (
        "ALTER TABLE ONLY public.items\n"
        "    ADD CONSTRAINT pk_items PRIMARY KEY (id);\n"
        "\n"
        "CREATE TABLE public.items (\n"
        "    id uuid NOT NULL\n"
        ");\n"
        "\n"
        "GRANT SELECT ON TABLE public.items TO app_user;\n"
    )


@pytest.mark.req("CTR-R17")
def test_the_dump_of_a_private_function_and_its_table_are_removed_with_their_constraints() -> None:
    snapshot = normalize(DUMP, EXCLUDED)

    assert "procrastinate" not in snapshot
    assert "restrict" not in snapshot
    assert "OWNER TO" not in snapshot


@pytest.mark.req("CTR-R17")
def test_the_body_of_a_function_keeps_its_own_comments() -> None:
    assert "-- a comment of the body stays" in normalize(DUMP, frozenset())


@pytest.mark.req("CTR-R17")
def test_the_settings_written_before_the_first_table_are_not_part_of_the_object_above_it() -> None:
    # `pg_dump` writes them once, after whichever object comes before its first table.
    function = "SELECT 1 $$;\n"
    settings = "\n\nSET default_tablespace = '';\n\nSET default_table_access_method = heap;\n"
    dump = DUMP.replace(function, function + settings)
    assert dump != DUMP

    assert normalize(dump, frozenset()) == normalize(DUMP, frozenset())


@pytest.mark.req("CTR-R17")
def test_a_setting_inside_the_body_of_a_function_is_kept() -> None:
    dump = DUMP.replace("SELECT 1 $$;", "\nSET default_tablespace = '';\nSELECT 1 $$;")

    assert "SET default_tablespace = '';" in normalize(dump, frozenset())


@pytest.mark.req("CTR-R17")
def test_the_order_of_the_dump_does_not_change_the_snapshot() -> None:
    objects, end = DUMP.split("--\n-- PostgreSQL database dump complete")
    blocks = objects.split("--\n-- Name:")
    shuffled = "--\n-- Name:".join([blocks[0], *reversed(blocks[1:])])
    shuffled += "--\n-- PostgreSQL database dump complete" + end

    assert normalize(shuffled, EXCLUDED) == normalize(DUMP, EXCLUDED)


@pytest.mark.req("CTR-R17")
def test_a_snapshot_is_made_from_a_dump_and_its_exclusion_file() -> None:
    names = "# a comment\n\nprocrastinate_fetch_job_v2\nprocrastinate_jobs\n"

    assert snapshot_from_dump(DUMP, names, FASTAPI) == normalize(DUMP, EXCLUDED)


@pytest.mark.req("CTR-R18")
def test_an_object_of_the_job_engine_left_out_of_the_file_is_reported() -> None:
    with pytest.raises(ValueError, match="still holds objects of 'procrastinate'"):
        snapshot_from_dump(DUMP, "procrastinate_jobs\n", FASTAPI)


@pytest.mark.req("CTR-R18")
def test_an_entry_that_names_no_object_is_reported() -> None:
    names = "procrastinate_fetch_job_v2\nprocrastinate_jobs\nprocrastinate_gone\n"

    assert unused_exclusions(DUMP, frozenset(parse_exclusions(names))) == ["procrastinate_gone"]
    with pytest.raises(ValueError, match="procrastinate_gone: names no object"):
        snapshot_from_dump(DUMP, names, FASTAPI)


@pytest.mark.req("CTR-R18")
def test_a_snapshot_with_no_private_object_leaks_nothing() -> None:
    assert leaked_private_objects("CREATE TABLE public.items ();", FASTAPI) == []
    assert leaked_private_objects("CREATE TABLE public.alembic_version ();", FASTAPI) == [
        "alembic_version"
    ]


@pytest.mark.req("CTR-R18")
def test_the_exclusion_file_names_the_bookkeeping_and_the_job_engine_only() -> None:
    names = ("alembic_version", "idx_procrastinate_jobs_x", "procrastinate_jobs")

    assert exclusion_problems(names, FASTAPI) == []
    assert exclusion_problems(("items",), FASTAPI) == [
        "items: neither a bookkeeping table of the migrations nor an object of the job engine"
    ]
    assert exclusion_problems(("procrastinate_a", "email_outbox"), FASTAPI) == [
        "email_outbox: neither a bookkeeping table of the migrations nor an object of the job engine",
        "the names are not sorted",
    ]
    assert exclusion_problems(("procrastinate_a", "procrastinate_a"), FASTAPI) == [
        "a name is listed twice"
    ]


@pytest.mark.req("CTR-R18")
def test_the_committed_exclusion_file_names_nothing_else() -> None:
    text = (REPOSITORY / FASTAPI.exclusions).read_text(encoding="utf-8")

    assert exclusion_problems(parse_exclusions(text), FASTAPI) == []
    assert "alembic_version" in parse_exclusions(text)


@pytest.mark.req("CTR-R17")
def test_the_committed_snapshot_holds_no_private_object_and_no_comment() -> None:
    snapshot = (REPOSITORY / SNAPSHOT).read_text(encoding="utf-8")

    assert leaked_private_objects(snapshot, FASTAPI) == []
    assert "OWNER TO" not in snapshot
    assert not any(line.startswith("-- Name:") for line in snapshot.splitlines())
    assert snapshot.endswith("\n")


@pytest.mark.req("CTR-R17")
def test_the_migration_url_encodes_what_a_url_cannot_carry() -> None:
    values = read_environment_defaults("# comment\nDB_OWNER_USER=app_owner\n")
    assert values == {"DB_OWNER_USER": "app_owner"}
    reserved_characters = "a@b/c"

    from repo_checks.schema_snapshot import DatabaseServer

    server = DatabaseServer(
        port="5433",
        template_database="t",
        superuser="s",
        owner="o w",
        owner_password=reserved_characters,
    )

    assert owner_url(server, "snapshot_1") == (
        "postgresql+psycopg://o%20w:a%40b%2Fc@127.0.0.1:5433/snapshot_1"
    )
