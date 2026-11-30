from conftest import seed


def found(fb, text):
    return [(hit.kind, hit.id) for hit in fb.search(text)]


def test_search_finds_sites_assets_and_findings(fb) -> None:
    ids = seed(fb)
    assert found(fb, "harbour") == [("site", ids["harbour"]), ("asset", ids["burner"])]
    assert found(fb, "leak") == [("finding", ids["leak"])]
    assert found(fb, "fd-7") == [("asset", ids["door"])]


def test_every_word_must_match_and_the_last_may_be_a_start(fb) -> None:
    ids = seed(fb)
    assert found(fb, "hill sch") == [("site", ids["school"]), ("asset", ids["door"])]
    assert found(fb, "hill boiler") == []


def test_search_follows_changes(fb) -> None:
    ids = seed(fb)
    fb.update_site(ids["harbour"], name="Quay depot")
    assert found(fb, "harbour") == []
    assert found(fb, "quay depot") == [("site", ids["harbour"]), ("asset", ids["burner"])]
    fb.tag(ids["stuck"], "urgent")
    assert found(fb, "urgent") == [("finding", ids["stuck"])]
    fb.remove_finding(ids["stuck"])
    assert found(fb, "urgent") == []


def test_search_after_undo_and_reopening(fb, path) -> None:
    ids = seed(fb)
    fb.update_site(ids["school"], name="Valley school")
    fb.undo()
    assert found(fb, "valley") == []
    assert found(fb, "hill") == [("site", ids["school"]), ("asset", ids["door"])]
    fb.store.save(path)
    from fieldbook import Fieldbook

    again = Fieldbook.open(path)
    assert found(again, "leak") == [("finding", ids["leak"])]


def test_search_by_severity_and_tag(fb) -> None:
    ids = seed(fb)
    assert found(fb, "critical") == [("finding", ids["stuck"])]
    assert found(fb, "plumbing") == [("finding", ids["leak"])]
