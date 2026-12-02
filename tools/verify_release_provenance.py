"""Verify release bytes against the independently selected RoutineKeel build."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from release import verify_release_manifest

REPOSITORY = "AllanYiin/RoutineKeel"
WORKFLOW = f"{REPOSITORY}/.github/workflows/packages.yml"
SOURCE_REF = "refs/heads/main"
SHA = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
ASSET = re.compile(r"[A-Za-z0-9_.-]+\.zip")


def _sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _assets(directory):
    sums = directory / "SHA256SUMS"
    if sums.is_symlink() or not sums.is_file():
        raise ValueError("Missing regular SHA256SUMS")
    result = {}
    for line in sums.read_text(encoding="utf-8-sig").splitlines():
        digest, name = line.split(maxsplit=1)
        if not SHA256.fullmatch(digest) or not ASSET.fullmatch(name) or name in result:
            raise ValueError("Invalid or duplicate release checksum entry")
        result[name] = digest
    if not result:
        raise ValueError("Empty release checksum list")
    return result


def _verify_with_cli(common, artifact_sha, arguments):
    try:
        process = subprocess.run([*common, *arguments], encoding="utf-8", errors="replace",
                                 capture_output=True, timeout=40, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "VERIFIER_UNAVAILABLE"
    if process.returncode:
        diagnostic = process.stderr.lower()
        if "no attestations found" in diagnostic:
            return "ATTESTATION_MISSING"
        if any(part in diagnostic for part in ("gh auth login", "connection refused", "no such host",
                                               "context deadline exceeded", "unknown flag")):
            return "VERIFIER_UNAVAILABLE"
        return "ATTESTATION_INVALID"
    try:
        verified = json.loads(process.stdout)
        subject_match = any(
            subject["digest"]["sha256"] == artifact_sha
            for entry in verified
            for subject in entry["verificationResult"]["statement"]["subject"]
        )
    except (KeyError, TypeError, ValueError):
        return "ATTESTATION_INVALID"
    return "verified" if subject_match else "DIGEST_MISMATCH"


def _verify_asset(gh, path, artifact_sha, commit, bundle, trusted_root):
    common = [gh, "attestation", "verify", str(path), "--repo", REPOSITORY,
              "--hostname", "github.com", "--format", "json", "--deny-self-hosted-runners",
              "--predicate-type", "https://slsa.dev/provenance/v1"]
    if bundle:
        common.extend(("--bundle", str(bundle)))
    if trusted_root:
        common.extend(("--custom-trusted-root", str(trusted_root)))
    signer = ["--signer-workflow", WORKFLOW, "--source-ref", SOURCE_REF]
    identity = ["--source-digest", commit, "--signer-digest", commit]
    result = _verify_with_cli(common, artifact_sha, signer + identity)
    if result != "ATTESTATION_INVALID":
        return result
    # A less restrictive check is diagnostic only. It never authorizes a release.
    if _verify_with_cli(common, artifact_sha, signer) == "verified":
        return "COMMIT_MISMATCH"
    if _verify_with_cli(common, artifact_sha, []) == "verified":
        return "SIGNER_MISMATCH"
    return result


def verify_provenance(directory, *, commit=None, bundle=None, trusted_root=None, offline=False, historical=False):
    directory = Path(directory).resolve()
    if not historical and (not isinstance(commit, str) or not SHA.fullmatch(commit)):
        raise ValueError("Supply the commit independently resolved for this release")
    expected = _assets(directory)
    names = sorted(expected)
    if not historical:
        names.extend(("SHA256SUMS", "versions.json"))
    gh = shutil.which("gh")
    unavailable = None
    if not gh:
        unavailable = "VERIFIER_UNAVAILABLE"
    elif (bundle is not None and not Path(bundle).is_file()) or (offline and bundle is None):
        unavailable = "ATTESTATION_MISSING"
    elif (trusted_root is not None and not Path(trusted_root).is_file()) or (offline and trusted_root is None):
        unavailable = "TRUST_ROOT_UNAVAILABLE"

    checks = {}
    for name in names:
        path = directory / name
        actual = _sha(path) if path.is_file() and not path.is_symlink() else None
        if actual is None or name in expected and actual != expected[name]:
            status = "DIGEST_MISMATCH"
        elif historical:
            status = "provenance_unavailable"
        else:
            status = unavailable or _verify_asset(gh, path, actual, commit, bundle, trusted_root)
        checks[name] = {"sha256": actual, "status": status}
    if not historical and all(item["status"] == "verified" for item in checks.values()):
        verify_release_manifest(directory, expected_channel="release", allow_provenance=True)
    accepted = "provenance_unavailable" if historical else "verified"
    ok = all(item["status"] == accepted for item in checks.values())
    return {"ok": ok, "status": accepted if ok else "verification_failed",
            "repository": REPOSITORY, "workflow": WORKFLOW, "commit": commit,
            "channel": "historical" if historical else "release", "assets": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--commit", help="Independent commit associated with the intended release")
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--trusted-root", type=Path, help="Independently trusted GitHub/Sigstore root")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--historical", action="store_true", help="Record historical checksums without a provenance claim")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = verify_provenance(args.release, commit=args.commit, bundle=args.bundle,
                                   trusted_root=args.trusted_root, offline=args.offline,
                                   historical=args.historical)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Release verification failed: {error}\n")
    encoded = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
