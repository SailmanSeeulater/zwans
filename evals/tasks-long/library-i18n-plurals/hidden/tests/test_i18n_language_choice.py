"""Which language (README, Languages, rules 7-10)."""

import pytest
from conftest import cli_seed, expect, seed
from shelfwise.errors import InvalidValue


def card_line(lang: str) -> str:
    return "  " + expect(lang, "member.card", card="100001")


def test_the_default_is_english(cli) -> None:
    cli_seed(cli)
    assert card_line("en") in cli("member", "show", "m1")[1]


def test_the_library_default(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("library", "language", "de")
    assert code == 0
    assert out.strip() == expect("en", "library.language_set", language="de")
    assert card_line("de") in cli("member", "show", "m1")[1]
    code, out, _ = cli("library", "show")
    assert out.splitlines() == [
        "Shelfwise Library",
        expect("de", "library.language_line", language="de"),
    ]


def test_the_environment_beats_the_default(cli) -> None:
    cli_seed(cli)
    cli("library", "language", "de")
    cli.env_lang("pl")
    assert card_line("pl") in cli("member", "show", "m1")[1]
    cli.env_lang("")
    assert card_line("de") in cli("member", "show", "m1")[1]


def test_the_option_beats_everything(cli) -> None:
    cli_seed(cli)
    cli("library", "language", "de")
    cli.env_lang("pl")
    assert card_line("fr") in cli("--lang", "fr", "member", "show", "m1")[1]


def test_the_language_is_decided_before_the_command_runs(cli) -> None:
    cli_seed(cli)
    code, out, _ = cli("library", "language", "pl")
    assert out.strip() == expect("en", "library.language_set", language="pl")
    code, out, _ = cli("library", "language", "fr")
    assert out.strip() == expect("pl", "library.language_set", language="fr")


def test_unknown_language_codes_on_the_command_line(cli) -> None:
    cli_seed(cli)
    code, out, err = cli("--lang", "es", "member", "show", "m1")
    assert code != 0
    assert "es" in err
    assert "100001" not in out
    cli.env_lang("DE")
    code, _, err = cli("member", "show", "m1")
    assert code != 0
    assert "DE" in err


def test_unknown_codes_elsewhere(cli, lib) -> None:
    ids = seed(lib)
    with pytest.raises(InvalidValue):
        lib.set_default_language("german")
    with pytest.raises(InvalidValue):
        lib.add_member("Hans", "100050", language="de-DE")
    with pytest.raises(InvalidValue):
        lib.update_member(ids["ada"], language="EN")
    assert lib.default_language == "en"
    assert lib.member(ids["ada"]).language is None
    cli_seed(cli)
    code, _, err = cli("library", "language", "xx")
    assert code != 0
    assert "xx" in err
    code, _, err = cli("member", "add", "Hans", "--card", "100050", "--language", "xx")
    assert code != 0


def test_member_languages_from_python(lib) -> None:
    ids = seed(lib)
    hans = lib.add_member("Hans Fallada", "100050", language="de")
    assert hans.language == "de"
    assert lib.update_member(ids["ada"], language="fr").language == "fr"
    assert lib.update_member(ids["ada"], email="countess@example.org").language == "fr"
    assert lib.update_member(ids["ada"], language="").language is None
    assert lib.member(ids["grace"]).language is None


def test_member_languages_from_the_command_line(cli) -> None:
    cli_seed(cli)
    cli("member", "add", "Hans Fallada", "--card", "100050", "--language", "de")
    assert "  " + expect("en", "member.language", language="de") in cli("member", "show", "m3")[1]
    cli("member", "edit", "m1", "--language", "pl")
    out = cli("member", "show", "m1")[1].splitlines()
    assert out[1:4] == [
        card_line("en"),
        "  " + expect("en", "member.email", email="ada@example.org"),
        "  " + expect("en", "member.language", language="pl"),
    ]
    cli("member", "edit", "m1", "--language", "default")
    assert "language" not in cli("member", "show", "m1")[1]
    assert cli("--json", "member", "show", "m3")[1].count('"language": "de"') == 1


def test_member_show_puts_the_language_after_the_home_branch(cli) -> None:
    cli("branch", "add", "MAIN", "Main Library")
    cli("member", "add", "Ada Lovelace", "--card", "100001", "--branch", "MAIN", "--language", "fr")
    lines = cli("member", "show", "m1")[1].splitlines()
    branch = lines.index("  " + expect("en", "member.branch", branch="Main Library"))
    assert lines[branch + 1] == "  " + expect("en", "member.language", language="fr")


def test_an_unreadable_data_file_errs_in_english_unless_asked(cli) -> None:
    cli.path.write_text("{broken", encoding="utf-8")
    code, _, err = cli("stats")
    assert code == 1
    assert err.startswith(expect("en", "cli.error", message=""))
    code, _, err = cli("--lang", "de", "stats")
    assert err.startswith(expect("de", "cli.error", message=""))
    assert "JSON" in err
    cli.env_lang("fr")
    code, _, err = cli("stats")
    assert err.startswith(expect("fr", "cli.error", message=""))
