from literature_bot.normalize import normalize_doi, normalize_title


def test_normalize_doi_removes_url_prefix_and_lowercases() -> None:
    assert normalize_doi(" https://doi.org/10.1000/ABC. ") == "10.1000/abc"


def test_normalize_title_lowercases_spaces_and_punctuation() -> None:
    assert (
        normalize_title(" Microelectrode-array:  Neuronal Culture! ")
        == "microelectrode array neuronal culture"
    )
