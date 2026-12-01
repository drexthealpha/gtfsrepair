"""Every kind of tampering must make the standalone script fail."""

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import pytest

from tests.certificate.helpers import run_verify
from tests.conftest import Job


@pytest.fixture
def files(repaired: Job, tmp_path: Path) -> Path:
    folder = tmp_path / "files"
    shutil.copytree(repaired.folder, folder)
    return folder


def restate(folder: Path, **changes: Any) -> None:
    """Rewrite the certificate so that its hashes match the tampered files."""
    path = folder / "certificate.json"
    certificate = json.loads(path.read_text())
    for name, file in (("output_zip_sha256", "output.zip"), ("change_list_sha256", "changes.json")):
        certificate[name] = hashlib.sha256((folder / file).read_bytes()).hexdigest()
    path.write_text(json.dumps(certificate | changes))


def edit_zip(folder: Path, name: str, old: str, new: str) -> None:
    """Change one file inside output.zip."""
    path = folder / "output.zip"
    with zipfile.ZipFile(path) as archive:
        content = {n: archive.read(n) for n in archive.namelist()}
    assert old.encode() in content[name]
    content[name] = content[name].replace(old.encode(), new.encode(), 1)
    with zipfile.ZipFile(path, "w") as archive:
        for entry, data in content.items():
            archive.writestr(entry, data)


def test_one_changed_byte_in_the_output_fails(files: Path) -> None:
    data = bytearray((files / "output.zip").read_bytes())
    data[len(data) // 2] ^= 1
    (files / "output.zip").write_bytes(bytes(data))
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "output.zip: sha256 differs" in text


def test_one_edited_change_row_fails(files: Path) -> None:
    path = files / "changes.json"
    path.write_text(path.read_text().replace('"row":4', '"row":3', 1))
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "changes.json: sha256 differs" in text


def test_an_edited_change_row_fails_even_with_new_hashes(files: Path) -> None:
    path = files / "changes.json"
    path.write_text(path.read_text().replace('"row":4', '"row":3', 1))
    restate(files)
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "MISMATCH" in text


def test_a_wrong_jar_fails(files: Path, tmp_path: Path) -> None:
    fake = tmp_path / "fake.jar"
    fake.write_bytes(b"not the validator")
    code, text = run_verify(files, jar=fake)
    assert code == 1
    assert "not gtfs-validator 9.0.0" in text


def test_a_wrong_jar_hash_in_the_certificate_fails(files: Path) -> None:
    restate(files, validator={"version": "9.0.0", "jar_sha256": "0" * 64})
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "another validator" in text


def test_an_unlisted_edit_fails(files: Path) -> None:
    edit_zip(files, "stops.txt", "Second", "Secand")
    restate(files)
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "stops.txt differs and no change lists it" in text


def test_a_lost_trip_fails(files: Path) -> None:
    edit_zip(files, "trips.txt", "R2,WK,T3,0,SH,B2\n", "")
    restate(files)
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "MISMATCH" in text


def test_a_made_up_quote_fails(files: Path) -> None:
    path = files / "changes.json"
    path.write_text(path.read_text().replace("Primary key (*)", "Rows may be deleted", 1))
    restate(files)
    code, text = run_verify(files, "--skip-validator")
    assert code == 1
    assert "quotes a sentence that is not" in text


def test_wrong_error_counts_fail(files: Path) -> None:
    restate(files, errors_after={"duplicate_key": 1}, verdict="improved")
    code, text = run_verify(files)
    assert code == 1
    assert "the validator reports {}" in text
