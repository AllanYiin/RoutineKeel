import base64
import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

from .errors import StudioError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_package_bytes(folder: Path):
    manifest = json.loads((folder / "flow.json").read_text(encoding="utf-8"))
    wheel = folder / manifest["package"]
    if wheel.parent != folder or wheel.is_symlink():
        raise StudioError("CONTRACT_MISMATCH", "流程包完整性不符。")
    return manifest, wheel.read_bytes()


def verify_package_bytes(manifest, wheel_bytes, *, members=()):
    """Validate the exact wheel bytes and return any members needed by the caller."""
    if digest(wheel_bytes) != manifest["sha256"]:
        raise StudioError("CONTRACT_MISMATCH", "流程包完整性不符。")
    wanted = set(members)
    retained = {}
    with zipfile.ZipFile(io.BytesIO(wheel_bytes)) as archive:
        names = archive.namelist()
        records = [n for n in names if n.endswith(".dist-info/RECORD")]
        if len(records) != 1 or len(names) != len(set(names)):
            raise StudioError("CONTRACT_MISMATCH", "流程 wheel 結構不正確。")
        record = records[0]
        try:
            record_bytes = archive.read(record)
            if record in wanted:
                retained[record] = record_bytes
            rows = list(csv.reader(io.StringIO(record_bytes.decode())))
            if {r[0] for r in rows} != set(names):
                raise StudioError("CONTRACT_MISMATCH", "wheel RECORD 不完整。")
            checked = {}
            for name, hashed, size in rows:
                if name == record:
                    continue
                if name not in checked:
                    data = archive.read(name)  # Reading the complete member also verifies its CRC.
                    if name in wanted:
                        retained[name] = data
                    actual = "sha256=" + base64.urlsafe_b64encode(
                        hashlib.sha256(data).digest()
                    ).decode().rstrip("=")
                    checked[name] = actual, str(len(data))
                if checked[name] != (hashed, size):
                    raise StudioError("CONTRACT_MISMATCH", "wheel RECORD 指紋不符。")
        except zipfile.BadZipFile as error:
            raise StudioError("CONTRACT_MISMATCH", "流程 wheel 已損毀。") from error
    return retained


def verify_package(folder: Path):
    manifest, wheel = read_package_bytes(folder)
    verify_package_bytes(manifest, wheel)
    return manifest
