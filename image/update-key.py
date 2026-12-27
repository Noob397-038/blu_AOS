"""Make Blu AOS's update signing key, once, on the build laptop:  python3 image/update-key.py [KEY]

KEY is where the private key goes (default ~/bluaos-build/keys/update-signing.pem). It is an Ed25519 key, written
readable by its owner only (0600) in a folder only its owner can enter (0700), and never anywhere inside a git
repository: the key that signs Blu AOS's updates never leaves this laptop and never goes into any repository. An
existing key is never overwritten: a new key would mean every installed Blu AOS refuses every update after it, until
it is reinstalled with the new public key.

The public key is written to bluaos/data/update-key.pub in this repository (it is no secret: every Blu AOS carries it,
in its read-only system, and checks every update against it). Run it again with --public to print the public key of
an existing private key.
"""

import os
import stat
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

REPO = Path(__file__).resolve().parents[1]
DEFAULT_KEY = Path.home() / "bluaos-build/keys/update-signing.pem"
PUBLIC = REPO / "bluaos/data/update-key.pub"


def in_a_repository(path: Path) -> bool:
    done = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return done.returncode == 0


def public_pem(private: Ed25519PrivateKey) -> bytes:
    return private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    key = Path(args[0]).expanduser() if args else DEFAULT_KEY
    if "--public" in argv:
        private = serialization.load_pem_private_key(key.read_bytes(), password=None)
        sys.stdout.write(public_pem(private).decode())
        return 0
    if key.exists():
        print(f"{key} exists already: not overwritten (its public key: --public)", file=sys.stderr)
        return 1
    key.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if in_a_repository(key.parent):
        print(f"{key.parent} is inside a git repository: the signing key never goes into one", file=sys.stderr)
        return 1
    os.chmod(key.parent, 0o700)
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    descriptor = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(pem)
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    PUBLIC.write_bytes(public_pem(private))
    print(f"made {key} (0600, owner only); its public key is in {PUBLIC.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
