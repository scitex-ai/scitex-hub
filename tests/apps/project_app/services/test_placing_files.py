"""New files in a project never replace one that is there without being told to.

Real files, links and threads in a real folder; nothing is faked.
"""

import os
import threading
import unicodedata

import pytest

from apps.infra.project_app.services.placing_files import (
    KEEP_BOTH,
    REFUSE,
    REPLACE,
    InvalidPlace,
    NamesTaken,
    check_names,
    copy_new,
    mode_after,
    move_new,
    numbered,
    place,
)


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "lab"
    folder.mkdir()
    (folder / "S01.pdf").write_bytes(b"first batch")
    return folder


def _files(root):
    """Everything in the project: ``{path: bytes}`` ("dir" for a folder)."""
    return {
        path.relative_to(root).as_posix(): (
            "dir" if path.is_dir() else path.read_bytes()
        )
        for path in root.rglob("*")
    }


def _refused(call, error=NamesTaken):
    with pytest.raises(error) as caught:
        call()
    return caught.value


def test_a_taken_name_is_refused_and_the_old_file_stays(root):
    # Arrange
    batch = [("S01.pdf", [b"second"]), ("scans/S02.pdf", [b"second"])]
    # Act
    taken = _refused(lambda: place(root, batch))
    # Assert
    assert (taken.names, taken.folders, _files(root)) == (
        ["S01.pdf"],
        [],
        {"S01.pdf": b"first batch"},
    )


def test_all_taken_names_are_listed(root):
    # Arrange
    (root / "S02.pdf").write_bytes(b"x")
    batch = [("S01.pdf", [b""]), ("S02.pdf", [b""]), ("S03.pdf", [b""])]
    # Act
    taken = _refused(lambda: place(root, batch))
    # Assert
    assert taken.names == ["S01.pdf", "S02.pdf"]


def test_replace_takes_the_name_and_leaves_nothing_else(root):
    # Arrange
    batch = [("S01.pdf", [b"sec", b"ond"]), ("scans/S02.pdf", [b"new"])]
    # Act
    placed = place(root, batch, REPLACE)
    # Assert
    assert ([(p.path, p.size, p.replaced) for p in placed], _files(root)) == (
        [("S01.pdf", 6, True), ("scans/S02.pdf", 3, False)],
        {"S01.pdf": b"second", "scans": "dir", "scans/S02.pdf": b"new"},
    )


def test_replace_keeps_the_permissions_of_the_old_file(root):
    # Arrange
    (root / "S01.pdf").chmod(0o750)
    # Act
    place(root, [("S01.pdf", [b"second"])], REPLACE)
    # Assert
    assert (root / "S01.pdf").stat().st_mode & 0o777 == 0o750


def _owned(mode, uid, gid):
    return os.stat_result((0o100000 | mode, 1, 1, 1, uid, gid, 0, 0, 0, 0))


@pytest.mark.parametrize(
    ("old", "new", "mode"),
    [
        # from the terminal, replaced by the Hub: the old owner is the group now
        (_owned(0o644, 20036, 20036), (0, 20036), 0o664),
        (_owned(0o600, 20036, 20036), (0, 20036), 0o660),
        (_owned(0o755, 20036, 20036), (0, 20036), 0o775),
        (_owned(0o444, 20036, 20036), (0, 20036), 0o444),
        # the Hub's own file, or a group of other people: nothing is added
        (_owned(0o600, 1000, 1000), (1000, 1000), 0o600),
        (_owned(0o600, 20036, 20036), (0, 1000), 0o600),
    ],
)
def test_the_old_owner_can_still_edit_a_replaced_file(old, new, mode):
    # Arrange
    ours = _owned(0o644, *new)
    # Act
    after = mode_after(old, ours)
    # Assert
    assert after == mode


def test_keep_both_counts_up_and_names_the_result(root):
    # Arrange
    batch = [("S01.pdf", [b"second"])]
    # Act
    names = [place(root, batch, KEEP_BOTH)[0].path for _ in range(2)]
    # Assert
    assert (names, (root / "S01.pdf").read_bytes()) == (
        ["S01 (2).pdf", "S01 (3).pdf"],
        b"first batch",
    )


@pytest.mark.parametrize("choice", [REFUSE, REPLACE, KEEP_BOTH])
def test_a_folder_of_that_name_is_always_refused(root, choice):
    # Arrange
    (root / "results").mkdir()
    # Act
    taken = _refused(lambda: place(root, [("results", [b"x"])], choice))
    # Assert
    assert (taken.folders, (root / "results").is_dir()) == (["results"], True)


@pytest.mark.parametrize("choice", [REFUSE, REPLACE])
def test_two_files_of_one_batch_do_not_replace_each_other(root, choice):
    # Arrange
    batch = [("new.txt", [b"a"]), ("new.txt", [b"b"])]
    # Act
    taken = _refused(lambda: place(root, batch, choice))
    # Assert
    assert (taken.names, "new.txt" in _files(root)) == (["new.txt"], False)


def test_two_files_of_one_batch_are_both_kept_when_asked(root):
    # Arrange
    batch = [("new.txt", [b"a"]), ("new.txt", [b"b"])]
    # Act
    place(root, batch, KEEP_BOTH)
    # Assert
    assert (_files(root)["new.txt"], _files(root)["new (2).txt"]) == (b"a", b"b")


def test_a_link_is_replaced_and_not_followed(root):
    # Arrange
    (root / "link.txt").symlink_to("S01.pdf")
    # Act
    place(root, [("link.txt", [b"new"])], REPLACE)
    # Assert
    assert (
        (root / "link.txt").is_symlink(),
        (root / "link.txt").read_bytes(),
        (root / "S01.pdf").read_bytes(),
    ) == (False, b"new", b"first batch")


def test_a_link_to_nothing_is_a_taken_name(root):
    # Arrange
    (root / "link.txt").symlink_to("not-there")
    # Act
    _refused(lambda: place(root, [("link.txt", [b"new"])]))
    # Assert
    assert not (root / "not-there").exists()


@pytest.mark.parametrize(
    "path",
    ["", "/etc/x", "../x", "a/../../x", "..", "a/", "out/x", "S01.pdf/x", "é" * 200],
)
def test_a_path_that_is_no_place_in_the_project_is_refused(root, path):
    # Arrange
    outside = root.parent / "outside"
    outside.mkdir()
    (root / "out").symlink_to(outside)
    # Act
    _refused(lambda: place(root, [(path, [b"x"])], REPLACE), InvalidPlace)
    # Assert
    assert ((root / "S01.pdf").read_bytes(), list(outside.iterdir())) == (
        b"first batch",
        [],
    )


def test_a_folder_swapped_for_a_link_meanwhile_is_not_followed(root):
    # Arrange
    outside = root.parent / "outside"
    outside.mkdir()
    (root / "scans").mkdir()

    def chunks():
        (root / "scans").rmdir()
        (root / "scans").symlink_to(outside)
        yield b"x"

    # Act
    _refused(lambda: place(root, [("scans/a.txt", chunks())]), OSError)
    # Assert
    assert list(outside.iterdir()) == []


def test_a_name_taken_during_the_upload_takes_the_whole_batch_back(root):
    # Arrange
    def chunks():
        yield b"ours"
        (root / "late.txt").write_bytes(b"theirs")

    batch = [("new/early.txt", [b"ours"]), ("late.txt", chunks())]
    # Act
    taken = _refused(lambda: place(root, batch))
    # Assert
    assert (taken.names, _files(root)) == (
        ["late.txt"],
        {"S01.pdf": b"first batch", "late.txt": b"theirs"},
    )


def test_a_failed_replace_puts_the_old_file_back(root):
    # Arrange
    def chunks():
        yield b"ours"
        (root / "late").mkdir()

    batch = [("S01.pdf", [b"second"]), ("late", chunks())]
    # Act
    _refused(lambda: place(root, batch, REPLACE))
    # Assert
    assert _files(root) == {"S01.pdf": b"first batch", "late": "dir"}


def test_an_upload_that_breaks_off_leaves_nothing(root):
    # Arrange
    def chunks():
        yield b"half"
        raise ConnectionError

    # Act
    _refused(lambda: place(root, [("scans/a.txt", chunks())]), ConnectionError)
    # Assert
    assert _files(root) == {"S01.pdf": b"first batch"}


def _at_the_same_moment(root, count, choice):
    """*count* uploads of ``new.txt`` that get to naming their file together."""
    gate = threading.Barrier(count)
    results = [None] * count

    def upload(number):
        def chunks():
            yield str(number).encode()
            gate.wait(timeout=20)

        try:
            results[number] = place(root, [("new.txt", chunks())], choice)[0].path
        except NamesTaken as taken:
            results[number] = taken

    threads = [threading.Thread(target=upload, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_of_simultaneous_uploads_one_gets_the_name(root):
    # Arrange
    count = 12
    # Act
    results = _at_the_same_moment(root, count, REFUSE)
    # Assert
    winner = results.index("new.txt")
    assert (
        sum(isinstance(r, NamesTaken) for r in results),
        _files(root),
    ) == (count - 1, {"S01.pdf": b"first batch", "new.txt": str(winner).encode()})


def test_simultaneous_uploads_are_all_kept_when_asked(root):
    # Arrange
    count = 12
    # Act
    paths = _at_the_same_moment(root, count, KEEP_BOTH)
    # Assert
    assert {path: (root / path).read_bytes() for path in paths} == {
        path: str(number).encode() for number, path in enumerate(paths)
    } and len(set(paths)) == count


def test_simultaneous_replacing_leaves_one_whole_file(root):
    # Arrange
    count = 12
    # Act
    paths = _at_the_same_moment(root, count, REPLACE)
    # Assert
    assert (set(paths), sorted(_files(root))) == (
        {"new.txt"},
        ["S01.pdf", "new.txt"],
    )


def test_the_two_unicode_forms_of_a_name_are_both_kept(root):
    # Arrange
    mac = unicodedata.normalize("NFD", "データ.pdf")
    other = unicodedata.normalize("NFC", "データ.pdf")
    # Act
    place(root, [(other, [b"nfc"])])
    place(root, [(mac, [b"nfd"])], REPLACE)
    # Assert
    assert (_files(root)[other], _files(root)[mac]) == (b"nfc", b"nfd")


def test_names_in_other_case_are_both_kept(root):
    # Arrange
    batch = [("s01.PDF", [b"other"])]
    # Act
    place(root, batch, REPLACE)
    # Assert
    assert _files(root) == {"S01.pdf": b"first batch", "s01.PDF": b"other"}


def test_checking_names_saves_nothing(root):
    # Arrange
    paths = ["S01.pdf", "scans/S02.pdf"]
    # Act
    taken = _refused(lambda: check_names(root, paths))
    # Assert
    assert (taken.names, _files(root)) == (["S01.pdf"], {"S01.pdf": b"first batch"})


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("S01.pdf", "S01 (2).pdf"),
        ("a.tar.gz", "a (2).tar.gz"),
        ("Makefile", "Makefile (2)"),
        (".env", ".env (2)"),
        ("a.b.txt", "a.b (2).txt"),
    ],
)
def test_the_number_goes_before_the_ending(name, expected):
    # Arrange
    number = 2
    # Act
    result = numbered(name, number)
    # Assert
    assert result == expected


def test_a_very_long_name_is_shortened_to_make_room(root):
    # Arrange
    name = "長" * 83 + ".pdf"
    (root / name).write_bytes(b"x")
    # Act
    path = place(root, [(name, [b"y"])], KEEP_BOTH)[0].path
    # Assert
    assert (len(os.fsencode(path)) <= 255, path.endswith(" (2).pdf")) == (True, True)


@pytest.mark.parametrize("step", [copy_new, move_new])
def test_moving_and_copying_do_not_replace(root, step):
    # Arrange
    (root / "other.txt").write_bytes(b"other")
    (root / "link.txt").symlink_to("not-there")
    # Act
    for target in ("other.txt", "link.txt"):
        _refused(lambda: step(root, root / "S01.pdf", root / target), FileExistsError)
    # Assert
    assert ((root / "S01.pdf").exists(), (root / "other.txt").read_bytes()) == (
        True,
        b"other",
    )


def test_a_file_a_folder_and_a_link_are_moved(root):
    # Arrange
    (root / "folder").mkdir()
    (root / "folder" / "in.txt").write_bytes(b"in")
    (root / "link").symlink_to("a.pdf")
    # Act
    move_new(root, root / "S01.pdf", root / "a.pdf")
    move_new(root, root / "folder", root / "moved")
    move_new(root, root / "link", root / "link2")
    # Assert
    assert (_files(root), os.readlink(root / "link2")) == (
        {
            "a.pdf": b"first batch",
            "moved": "dir",
            "moved/in.txt": b"in",
            "link2": b"first batch",
        },
        "a.pdf",
    )


@pytest.mark.parametrize("step", [copy_new, move_new])
@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("S01.pdf", "../beside/x"),
        ("S01.pdf", "out/x"),
        ("../beside/kept.txt", "x"),
        ("out/kept.txt", "x"),
        ("S01.pdf", ".."),
    ],
)
def test_nothing_is_moved_or_copied_across_the_root(root, step, source, target):
    # Arrange
    beside = root.parent / "beside"
    beside.mkdir()
    (beside / "kept.txt").write_bytes(b"kept")
    (root / "out").symlink_to(beside)
    # Act
    _refused(lambda: step(root, root / source, f"{root}/{target}"), InvalidPlace)
    # Assert
    assert (sorted(p.name for p in root.iterdir()), _files(beside)) == (
        ["S01.pdf", "out"],
        {"kept.txt": b"kept"},
    )


@pytest.mark.parametrize(
    ("umask", "mode"), [(0o022, 0o644), (0o002, 0o664), (0o007, 0o660), (0, 0o664)]
)
def test_a_new_file_gets_the_usual_mode_and_never_one_for_all_to_write(
    root, umask, mode
):
    # Arrange
    before = os.umask(umask)
    # Act
    try:
        place(root, [("new.txt", [b"x"])])
    finally:
        os.umask(before)
    # Assert
    assert (root / "new.txt").stat().st_mode & 0o777 == mode
