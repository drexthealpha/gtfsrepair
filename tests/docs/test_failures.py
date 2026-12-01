"""docs/FAILURES.md lists every error code with the sentence of the code."""

import re
from pathlib import Path

from gtfsrepair.errors import GtfsRepairError

TEXT = (Path(__file__).resolve().parents[2] / "docs" / "FAILURES.md").read_text(encoding="utf-8")
NOT_SHOWN = {"cassette_missing"}


def kinds(base: type[GtfsRepairError]) -> list[type[GtfsRepairError]]:
    return [base, *(item for child in base.__subclasses__() for item in kinds(child))]


def test_every_code_and_sentence_is_listed() -> None:
    for kind in kinds(GtfsRepairError):
        if kind.code in NOT_SHOWN:
            continue
        assert f"`{kind.code}`" in TEXT, kind.code
        assert kind.sentence in TEXT, kind.sentence


def test_no_unknown_code_is_listed() -> None:
    known = {kind.code for kind in kinds(GtfsRepairError)}
    assert set(re.findall(r"^\| [^|]+ \| `([a-z_]+)` \|", TEXT, re.M)) <= known
