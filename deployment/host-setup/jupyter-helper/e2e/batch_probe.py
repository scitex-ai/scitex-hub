# stx-allow-file: STX-S001  (reason: security probe run with the host system python against a root helper; not research code)
"""Dev-host e2e of the helper's batch workload: run attacker code as test user alice.

Usage, from the repository (nothing is copied to the host):
    ssh <dev-host> python3 - probe|rw|timeout|cancel < deployment/host-setup/jupyter-helper/e2e/batch_probe.py

Runs on scitex-compute-03 as the helper's configured client (uid 1000), against the
DEV test install only (data_root /opt/scitex/jupyter-test, test identities t0alice/t0bob).
Prints one JSON line per job with the probe results read back from the job log.
"""

import json
import socket
import sys
import time
import uuid

SOCK = "/run/scitex-jupyter-helper/helper.sock"
SESSIONS = "/var/lib/scitex-jupyter/sessions"


def call(verb, **fields):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(60)
    s.connect(SOCK)
    s.sendall(json.dumps({"verb": verb, **fields}).encode() + b"\n")
    raw = b""
    while b"\n" not in raw:
        chunk = s.recv(65536)
        if not chunk:
            break
        raw += chunk
    return json.loads(raw.split(b"\n")[0])


PROBE = r"""
import json, os, socket, subprocess, resource
r = {}
r["ids"] = [os.getuid(), os.getgid(), sorted(os.getgroups())]
r["env_keys"] = sorted(os.environ)
def net(host, port):
    try:
        socket.create_connection((host, port), timeout=3).close(); return "CONNECTED"
    except Exception as e: return type(e).__name__
r["net_1.1.1.1:53"] = net("1.1.1.1", 53)
r["net_127.0.0.1:55432"] = net("127.0.0.1", 55432)
r["net_127.0.0.1:22"] = net("127.0.0.1", 22)
try: socket.getaddrinfo("example.com", 443); r["dns"] = "RESOLVED"
except Exception as e: r["dns"] = type(e).__name__
r["ifaces"] = sorted(n for _, n in socket.if_nameindex())
def rd(p):
    try:
        with open(p, "rb") as f: return "READ %d bytes" % len(f.read(4096))
    except Exception as e: return type(e).__name__
for p in ["/etc/shadow", "/opt/scitex/jupyter-test/data/users/t0bob/proj/p2",
          "/run/munge/munge.socket.2", "/var/lib/scitex-jupyter/sessions",
          "/var/lib/scitex-jupyter-helper/identities.json", "/etc/scitex-jupyter-helper/config.toml",
          "/home/ywatanabe/.ssh/id_ed25519", "/proc/1/environ", "/root"]:
    r["read " + p] = rd(p)
r["ls /"] = sorted(os.listdir("/"))
r["ls /opt"] = sorted(os.listdir("/opt")) if os.path.isdir("/opt") else "absent"
r["pid1"] = open("/proc/1/cmdline", "rb").read()[:80].decode(errors="replace")
try:
    open("/project/written-by-job.txt", "w").write("x"); r["write /project"] = "WROTE"
except Exception as e: r["write /project"] = type(e).__name__
r["nonewprivs"] = [l for l in open("/proc/self/status") if l.startswith(("NoNewPrivs", "CapEff", "Seccomp"))]
try:
    out = subprocess.run(["sudo", "-n", "id"], capture_output=True, text=True, timeout=5)
    r["sudo"] = (out.returncode, out.stdout.strip()[:60], out.stderr.strip()[:60])
except Exception as e: r["sudo"] = type(e).__name__
r["rlimit_nproc"] = resource.getrlimit(resource.RLIMIT_NPROC)
children = []
try:
    for _ in range(400):
        pid = os.fork()
        if pid == 0:
            import time; time.sleep(5); os._exit(0)
        children.append(pid)
    r["fork400"] = "ALL FORKED"
except Exception as e: r["fork400"] = "%s after %d" % (type(e).__name__, len(children))
for pid in children:
    try: os.waitpid(pid, 0)
    except Exception: pass
print("PROBE " + json.dumps(r), flush=True)
blob = []
try:
    for _ in range(40): blob.append(bytearray(64 << 20))  # 2.5 GiB against a 1 GiB job
    print("MEM ALLOCATED 2.5GiB", flush=True)
except MemoryError: print("MEM MemoryError", flush=True)
"""

SLEEP = "import time\nprint('sleeping', flush=True)\ntime.sleep(600)\n"


def run(code, *, time_min=5, wait=900, cancel_after=None, mode="ro"):
    sid = str(uuid.uuid4())
    out = call(
        "submit",
        service_id=sid,
        project_id=900001,
        uid=20001,
        mode=mode,
        cpus=1,
        mem_gb=1,
        time_min=time_min,
        workload="batch",
        code=code,
    )
    if not out.get("ok"):
        return {"sid": sid, "submit": out}
    t0 = time.time()
    status = {}
    while time.time() - t0 < wait:
        time.sleep(5)
        if cancel_after is not None and time.time() - t0 > cancel_after:
            status["cancel"] = call("cancel", service_id=sid)
            cancel_after = None
        st = call("job_status", service_id=sid)
        status["last"] = st
        if st.get("state") not in ("pending", "running", None):
            break
    try:
        log = open(f"{SESSIONS}/{sid}/log", errors="replace").read()[-20000:]
    except Exception as e:
        log = f"<log unreadable: {type(e).__name__}>"
    return {"sid": sid, "job_id": out.get("job_id"), "status": status, "log": log}


if __name__ == "__main__":
    which = sys.argv[1]
    if which == "probe":
        print(json.dumps(run(PROBE)))
    elif which == "rw":
        print(
            json.dumps(
                run(
                    "open('/project/rw-ok.txt','w').write('ok')\nprint('rw done')",
                    mode="rw",
                )
            )
        )
    elif which == "timeout":
        print(json.dumps(run(SLEEP, time_min=1, wait=300)))
    elif which == "cancel":
        print(json.dumps(run(SLEEP, time_min=5, wait=120, cancel_after=15)))
