"""A small real server on this machine that speaks clamd's protocol.

It finds the harmless EICAR test file, which is put together at run time so
that no scanner stops at this source file.
"""

import socket
import struct
import threading

EICAR = (
    "X5O!P%@AP[4" + "\\PZX54(P^)7CC)7}$EICAR" + "-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
).encode()
FOUND = "Eicar-Test-Signature"


class Clamd:
    """Answers INSTREAM and VERSION, and keeps every file it was sent.

    ``refuses``: files that hold these bytes get an error instead of an answer.
    ``dies_on``: the server closes for good when it is sent these bytes.
    ``on_sent``: called when a file has arrived, before the answer.
    """

    def __init__(self, refuses=None, dies_on=None):
        self.refuses, self.dies_on, self.sent = refuses, dies_on, []
        self.on_sent = lambda: None
        self.link = socket.create_server(("127.0.0.1", 0))
        self.address = f"127.0.0.1:{self.link.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self.link.close()

    def _serve(self):
        while True:
            try:
                peer, _ = self.link.accept()
            except OSError:
                return
            with peer, peer.makefile("rb") as stream:
                if not self._answer(peer, stream):
                    self.link.close()
                    return

    def _answer(self, peer, stream) -> bool:
        command = b""
        while not command.endswith(b"\0"):
            command += stream.read(1)
        if command == b"zVERSION\0":
            peer.sendall(b"ClamAV 1.4.2/27400/Tue Dec 22\0")
            return True
        data = b""
        while size := struct.unpack("!I", stream.read(4))[0]:
            data += stream.read(size)
        if self.dies_on and self.dies_on in data:
            return False
        self.sent.append(data)
        self.on_sent()
        if self.refuses and self.refuses in data:
            peer.sendall(b"Can't allocate memory ERROR\0")
        elif EICAR in data:
            peer.sendall(f"stream: {FOUND} FOUND\0".encode())
        else:
            peer.sendall(b"stream: OK\0")
        return True


# EOF
