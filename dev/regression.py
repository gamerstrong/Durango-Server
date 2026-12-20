"""Isolated authenticated restart and regression checks. Requires a locally built image."""
import json
import secrets
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
# Always isolate test volumes from the developer's Compose project.
compose = ["docker", "compose", "-p", "qa" + secrets.token_hex(8), "-f", "compose.dev.yaml"]


def run(*args, stdin=None):
    return subprocess.run(args, cwd=root, text=True, input=stdin, capture_output=True,
                          check=True, timeout=150).stdout.strip()


def execute(*args, stdin=None):
    return run(*compose, "exec", "-T", "server", *args, stdin=stdin)


def check(name, stdin=None):
    print("Running", name, flush=True)
    result = execute("dotnet", "test-client/DurangoTestClient.dll", "--" + name + "-check", stdin=stdin)
    if name != "account":
        print("PASS", name, flush=True)
    return result


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def start():
    run(*compose, "up", "-d", "--force-recreate", "--no-build", "--wait", "--wait-timeout", "90")
    cid = run(*compose, "ps", "-q", "server")
    state = json.loads(run("docker", "inspect", cid))[0]
    require(state["HostConfig"]["NetworkMode"] == "none" and not state["HostConfig"]["PortBindings"],
            "unexpected container network")
    require(execute("id", "-u") != "0", "root process")
    check("ready")
    return cid


def stop(cid):
    run(*compose, "stop", "server")
    state = json.loads(run("docker", "inspect", cid))[0]["State"]
    require(state["ExitCode"] == 0 and not state["OOMKilled"], "unclean SIGTERM")
    require("[shutdown] saved " in run(*compose, "logs", "server"), "shutdown save not observed")


def login(account, pin):
    info = json.loads(check("account", account + "\n" + pin + "\n"))
    require(info["bound"] and info["id"] == account, "account mismatch")
    return sorted((c["entity_id"], c["name"], c["level"]) for c in info["characters"])


if __name__ == "__main__":
    try:
        first = start()
        pin = str(secrets.randbelow(90000000) + 10000000)
        account = json.loads(check("account", "\n" + pin + "\n"))["id"]
        check("create")
        before = login(account, pin)
        require(len(before) == 1 and before[0][0] and before[0][2] is not None, "no saved character")
        stop(first)
        second = start()
        require(first != second and before == login(account, pin), "lost character after recreation")
        execute("test", "-s", "saves/world.json")
        print("PASS authenticated restart and volume persistence", flush=True)
        for name in ("smoke", "party-gate", "warp-accelerator-gate", "multi", "presence",
                     "fallback", "recipe", "radiotower"):
            check(name)
        stop(second)
    finally:
        # Delete only the disposable project created by this invocation.
        run(*compose, "down", "--volumes")
