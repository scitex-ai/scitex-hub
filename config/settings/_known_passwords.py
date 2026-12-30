"""Passwords and keys of examples and defaults, which production never accepts.

Only their scrypt hash stands here (of the value without outer spaces, in small
letters). To add one:

    python -c "import getpass; from config.settings._known_passwords import hashed; print(
        hashed(getpass.getpass()))"
"""

from __future__ import annotations

import hashlib

#: One salt for all: the list is searched, it does not guard an account.
_SALT = b"scitex-hub: values that production refuses"

KNOWN_HASHES = frozenset(
    {
        "01c98196f76656a90e730548fbc44f14001e3a552aafb768b1478c4aeb6c7fc2",
        "068cc84f5351c87d899ccec46799aef56b838e64cb1fd97b327bc6c80865237e",
        "078fb405710baadfb8841da0dca4af65bf4ca23776ebbe01351f7e6f3cdb9f43",
        "22742c45c689e7e12aeb1962330bb5c2120810e1ab3d8ce770d871105b9b11b7",
        "26b3858080fddc4fae86232ec7fd668f4e5fe29017980f86a40cfa1bf5729638",
        "2cee6934c9ceca228e379deb447fcd5d8e00edde33cc07584534545350d10c0c",
        "32227832ff08c90f64067d9afb5e8fa5d8321a4ba3838ed1d1cf971f4c8cb9b6",
        "361fb2d1e25a23673e21c91e20c6d0a465e89e37b1739b7d4d902222367bbfa4",
        "3c470b11fb8e05f9d26f4b99d09fe34ba48bd4b00a9f6a3e2e4529afdb8fe54b",
        "50ca75951162c84220a97eb8825ed800e5aca03b1cff460a5cc9d0ebf44b3f23",
        "5f70b99eadecee9a1a3e6d248517ce7472f34ddc462d7f688848e32026b84342",
        "66daca9d4002a8312afceb70aa04660a9a3c866a5cb219cd13eb88ad6b375b10",
        "6b4e0f4a565953e134f0d11bc1ddec9faf07c681c9922e6d0f481d7375aea4c8",
        "79a40445a4dd55241dc5d7edc25f70f5d734f9d507635dffa4e41cf2f65173ad",
        "7bbc7f53b7092994202e90955ab87f20ce9e217a9242af0d07c94ba94ae8a93c",
        "957b131794004804442750273dd43d33876308cb69cdc21c469b0ef81327b1a2",
        "9597d3849057dd226334240685e6e6c24d499e2b72f7abab81c435bc395a7a0f",
        "a86ef60fd2025526e47eaf7978193a1ad93b847fb9e4a9a1392cdb8ced4fe2a9",
        "bf303a50c70e74312c418090e5a12052e654270c6d81ac4b2334b883dc90182b",
        "c2ee1e37a2f632db1825d948e2fcfb88399cb94af7e40f5845d9cd2924388cbe",
        "ca3df5770173756821e852d0216937b1d3a3fcd914cbd12241470c6179da485a",
        "cb693a64cbefeb3c2209e87462444bed62ff5039b6a3feadaea67fb2a8eb8209",
        "cb71aad419e6bd740cc71faa831013477b546617cd480101f242dc6971869f17",
        "db45f4d91b19a4350792e09335fcfd37bf2697ec2d8c41c85fb6d293410af54b",
        "e44a13a31fecc5b8bb44a427dff410be7aafa719ee8b647fe8ddc40f2a5a1220",
        "f3917b5d36744aa9656524d77335da044a0a08c4d4acc9fa07901fcf9b1da820",
        "ff5a659411fafd1fae460605dba620552c0524e8afddb3d029b788b40ab0d7c3",
    }
)


def hashed(value: str) -> str:
    """The hash of *value*, whatever its case and outer spaces."""
    plain = value.strip().casefold().encode("utf-8")
    return hashlib.scrypt(plain, salt=_SALT, n=2**14, r=8, p=1, dklen=32).hex()


def is_known(value: str) -> bool:
    """Whether *value* is one of them."""
    return hashed(value) in KNOWN_HASHES
