# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""This repository is public: machine and account identifiers must stay out of it.

The test reads every tracked text file and fails if one names a personal home
directory, a personal e-mail address, a tailnet host, a private or
carrier-grade NAT IPv4 address, or a password-manager item identifier.
"""
import ipaddress
import re
import shutil
import subprocess
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN.parents[1]

HOME_PATH = re.compile(r"(?:/Users|/home)/(?!example\b)[A-Za-z0-9._-]+")
EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
TAILNET_HOST = re.compile(r"\b[a-z0-9-]+\.ts\.net\b")
# Password-manager item and vault identifiers are 26 characters of lowercase
# letters and the digits 2-7 (base32). Requiring at least one digit and one
# letter, and no adjacent identifier character, keeps ordinary words and hex
# hashes (40 or 64 characters, digits 0-9 and a-f) from matching. Measured on
# the tree when this test was added: zero 26-character [a-z2-7] runs exist.
ITEM_ID = re.compile(r"(?<![A-Za-z0-9_])(?=[a-z2-7]*[2-7])(?=[a-z2-7]*[a-z])[a-z2-7]{26}(?![A-Za-z0-9_])")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.]*\d)")

# Given as (first octets, prefix length) so that this file contains no
# dotted-quad address of its own for the scan to find.
PRIVATE_NETWORKS = [ipaddress.IPv4Network((bytes(octets).ljust(4, b"\0"), prefix)) for octets, prefix in
                    (((10,), 8), ((172, 16), 12), ((192, 168), 16), ((100, 64), 10))]
# Domains reserved for examples (RFC 2606 and RFC 6761).
RESERVED_DOMAINS = {"example.com", "example.org", "example.net", "example.invalid", "example.test"}
# Mailboxes that are not people: provider no-reply addresses used in commit
# trailers, and the SSH remote form git@github.com.
ALLOWED_ADDRESSES = {"noreply@anthropic.com", "noreply@github.com", "git@github.com"}


def is_personal_address(address: str, domain: str) -> bool:
    domain = domain.lower()
    if address.lower() in ALLOWED_ADDRESSES:
        return False
    if domain in RESERVED_DOMAINS or domain.endswith(tuple("." + d for d in RESERVED_DOMAINS)):
        return False
    return True


def candidate_files() -> list[Path]:
    """Tracked files in a Git checkout; every file under the plugin otherwise.

    An installed plugin is a copy of the plugin directory without the
    repository around it, so there is no index to ask. The copy holds only
    what was published, so scanning its files covers the same content.
    """
    in_checkout = (REPO_ROOT / ".git").exists() and PLUGIN.parent.name == "plugins"
    if in_checkout and shutil.which("git"):
        listing = subprocess.run(["git", "-C", str(REPO_ROOT), "ls-files", "-z"],
                                 check=True, capture_output=True).stdout
        return [REPO_ROOT / name for name in listing.decode().split("\0") if name]
    return [p for p in PLUGIN.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and ".git" not in p.parts]


def findings_in(text: str) -> list[tuple[str, str]]:
    found = []
    for match in HOME_PATH.finditer(text):
        found.append(("home directory path", match.group(0)))
    for match in EMAIL.finditer(text):
        if is_personal_address(match.group(0), match.group(1)):
            found.append(("personal e-mail address", match.group(0)))
    for match in TAILNET_HOST.finditer(text):
        found.append(("tailnet host name", match.group(0)))
    for match in ITEM_ID.finditer(text):
        found.append(("password-manager item identifier", match.group(0)))
    for match in IPV4.finditer(text):
        try:
            address = ipaddress.ip_address(match.group(0))
        except ValueError:
            continue
        if any(address in network for network in PRIVATE_NETWORKS):
            found.append(("private or carrier-grade NAT IPv4 address", match.group(0)))
    return found


class NoPrivateMaterialTests(unittest.TestCase):
    def test_no_tracked_text_names_a_personal_machine_account_or_network(self):
        root = REPO_ROOT if (REPO_ROOT / ".git").exists() and PLUGIN.parent.name == "plugins" else PLUGIN
        problems = []
        for path in candidate_files():
            if not path.is_file():  # tracked but deleted in the working tree
                continue
            data = path.read_bytes()
            if b"\0" in data:
                continue
            try:
                text = data.decode()
            except UnicodeDecodeError:
                continue
            for kind, value in findings_in(text):
                problems.append(f"{path.relative_to(root)}: {kind}: {value}")
        self.assertEqual(problems, [], "private material in tracked files")


if __name__ == "__main__":
    unittest.main()
