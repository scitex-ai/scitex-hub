"""Passwords and keys of examples and defaults, which production never accepts.

Only their SHA-256 stands here (of the value without outer spaces, in small
letters). To add one:

    python -c 'import getpass, hashlib; print(hashlib.sha256(
        getpass.getpass().strip().casefold().encode()).hexdigest())'
"""

from __future__ import annotations

import hashlib

KNOWN_SHA256 = frozenset(
    {
        "139da44ec36d38a958ed92509ea8eb368a9cbfc5ea4aba8a5017ea25fd08840e",
        "175614b8234a0673b583d24a3bdc180de01474221021de6f44622d21ee12032d",
        "22868e95a409b535fd2c41cc79ee1f4190ce19dc4ea5c08a46f5f1fc27dfa4c7",
        "323925790ba2243220c1fd0f31e3c71223e8b7e7b499a27bb2ef3fb57abaa7e5",
        "3b7f880916a4220d890faffb20b3796e364691b3b3dd788fba438041ed7e0792",
        "55a2aa619c852bbc2a756b83696b60ab1b91ab7163f3e0d8463da815fb93a268",
        "5751a44782594819e4cb8aa27c2c9d87a420af82bc6a5a05bc7f19c3bb00452b",
        "584ce885974a94f7df783e0ff2756ea7151a74c3707536b864f8260fd84d65f4",
        "59fdd813376853696ef500254c78c6f9149daf6d37ea36ef38cb73b2abe8f7ef",
        "63b3a3866c74a39fa8716f4581bc33cdb4983e3c4f5e28a162b9c6678cd3e3f5",
        "6acc3a66c51fb1fb86aea91a247d7dead910b98f0269cce18f09c3717758dfc5",
        "6b850960234d136408552f5c4500c1c8a2f79591045f1cb5761f796b5bae7664",
        "777522f2e398b69462445a797d401a70675c13cb89535981a06f4bb4bfd0db7e",
        "8022ed624f060d739695c4e3e3022ae9b5e9c8d12f9f2791411a5f871c1dd8ed",
        "8cb64b0cd3c65ffe132f8db47cd619259570e7153cefb3ff259019075ce19d05",
        "8e834c66069a9b2d5258a053f961607a7f5bd9e5c89de392202694b2701cb63d",
        "943165ad2ba165845908fcf1847e29b74ecb01d0060279e2a1dffcea8cab4519",
        "9b8df6cd45d8335c6ed74c88943f775b54221f333e72ee2feb0f22433a05fc9e",
        "9e3959a009548510cff5c95a165435d4a3a1ffd17225867a6148b8309fcfb9bd",
        "a6b81d2d7792a04c79a5fd18d49f8566ca373f15d0f8eece854fdfab02411fd2",
        "b4edf5303d7b5ce727c535399e0075c22226887672ccb16f56d29d67f4af8eeb",
        "c360e140908b1cabda8072f5fecca2ba6f2951722fc713b5844b542eb86cd787",
        "d67d935b0455cce6564a042b30202e8ccd934afa40165291078b5b77d464097b",
        "e1b185d5d88e6646c1cde8f05564bb814683e42cff1dac7aed93c92f371177eb",
        "e5353294804cf9ce0d3e1f1907d8ab7f376e9cd046a032e7cc5b238783aefd53",
        "e6bd49fb7974c6950032b66555ec14213b0cfa4a105ff5e1208c8dd8584eb63b",
        "e93357eb205b8acd314a187b6be35e927184df4e6434314c0105dae3d32d7bda",
    }
)


def is_known(value: str) -> bool:
    """Whether *value* is one of them, whatever its case and outer spaces."""
    plain = value.strip().casefold().encode("utf-8")
    return hashlib.sha256(plain).hexdigest() in KNOWN_SHA256
