import pytest

from generator.freeze import check_frozen, current_hash


@pytest.fixture
def project(tmp_path):
    for name in ["data/test/answers.json", "data/seed/vendors.json", "policies/GEN-01.md"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("original", encoding="utf-8")
    return tmp_path


@pytest.fixture
def frozen(project):
    hash_file = project / "hash.txt"
    hash_file.write_text(current_hash(project), encoding="ascii")
    return project, hash_file


def test_unchanged_files_pass(frozen):
    check_frozen(*frozen)


@pytest.mark.parametrize(
    "name", ["data/test/answers.json", "data/seed/vendors.json", "policies/GEN-01.md"]
)
def test_changing_any_part_is_noticed(frozen, name):
    (frozen[0] / name).write_text("changed", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed after the freeze"):
        check_frozen(*frozen)


def test_adding_or_renaming_a_file_is_noticed(frozen):
    (frozen[0] / "data/test/answers.json").rename(frozen[0] / "data/test/other.json")
    with pytest.raises(RuntimeError, match="changed after the freeze"):
        check_frozen(*frozen)


def test_missing_hash_is_an_error(project):
    with pytest.raises(RuntimeError, match="not frozen yet"):
        check_frozen(project, project / "hash.txt")


def test_the_real_test_set_has_not_changed():
    check_frozen()
