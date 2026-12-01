"""I5: the input file is never modified."""

from gtfsrepair.validator.runner import sha256_file
from tests.conftest import Job


def test_input_is_untouched(repaired: Job) -> None:
    digest = repaired.graph.delivered["input.zip"]
    assert sha256_file(repaired.graph.blobs.path(digest)) == digest
    assert sha256_file(repaired.folder.parent / "feed.zip") == digest


def test_every_blob_still_matches_its_name(repaired: Job) -> None:
    for path in repaired.graph.blobs.root.iterdir():
        if path.is_file() and not path.name.endswith(".part"):
            assert sha256_file(path) == path.name
