"""Which SSH public keys are taken: real ones made by ssh-keygen, and damaged ones."""

import subprocess

import pytest

from apps.infra.accounts_app.utils.ssh_key_validator import SSHKeyValidator


def make(folder, *kind):
    path = folder / "key"
    subprocess.run(
        ["ssh-keygen", "-q", *kind, "-N", "", "-C", "ada@laptop", "-f", path],
        check=True,
    )
    listed = subprocess.run(
        ["ssh-keygen", "-l", "-f", f"{path}.pub"],
        check=True,
        capture_output=True,
        text=True,
    )
    return (folder / "key.pub").read_text().strip(), listed.stdout.split()[1]


@pytest.mark.parametrize(
    "kind",
    [
        ("-t", "ed25519"),
        ("-t", "ecdsa", "-b", "256"),
        ("-t", "ecdsa", "-b", "521"),
        ("-t", "rsa", "-b", "2048"),
    ],
    ids=lambda kind: "-".join(kind[1::2]),
)
def test_a_real_key_is_taken_with_its_fingerprint(tmp_path, kind):
    key, fingerprint = make(tmp_path, *kind)
    parsed = SSHKeyValidator.validate_and_parse(key)
    assert (parsed["valid"], parsed["fingerprint"], parsed["comment"]) == (
        True,
        fingerprint,
        "ada@laptop",
    )


@pytest.mark.parametrize(
    "damage",
    [
        lambda name, data: f"{name} {data[:-8]}",
        lambda name, data: f"{name} {data[:20]}",
        lambda name, data: f"{name} {'A' * 200}",
        lambda name, data: f"{name} not*base64",
        lambda name, data: f"ssh-rsa {data}",
        lambda name, data: data,
    ],
    ids=["cut", "cut-short", "zeros", "not-base64", "other-type", "no-type"],
)
def test_a_damaged_key_is_refused_with_a_reason(tmp_path, damage):
    name, data = make(tmp_path, "-t", "ed25519")[0].split()[:2]
    valid, _type, reason = SSHKeyValidator.validate_public_key(damage(name, data))
    assert not valid and reason
