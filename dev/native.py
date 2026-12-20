"""Run on standard GitHub Ubuntu hosts only. Keep all test records in disposable volumes."""
import io
import json
import os
import platform
import secrets
import statistics
import subprocess
import sys
import tarfile
import time

import regression as qa
from regression import check, execute, login, require, run, start, stop


def measure():
    run(*qa.compose, "create", "--no-build", "server")
    cid = run(*qa.compose, "ps", "-aq", "server")
    info = json.loads(run("docker", "inspect", cid))[0]
    require(info["HostConfig"]["NetworkMode"] == "none" and not info["HostConfig"]["PortBindings"],
            "expected complete network isolation")
    begin = time.monotonic()
    run("docker", "start", cid)
    while True:
        try:
            execute("dotnet", "test-client/DurangoTestClient.dll", "--ready-check")
            break
        except subprocess.CalledProcessError:
            if time.monotonic() - begin > 60:
                raise RuntimeError("readiness timeout") from None
            time.sleep(.1)
    print(f"START_SECONDS={time.monotonic() - begin:.3f} (docker start to first successful ready)")
    print("READY HTTP 8190, UDP knock 8191, TCP 8191 and 8192")
    arch = execute("uname", "-m")
    runtime = execute("dotnet", "--info")
    require(arch == platform.machine() and f"linux-{sys.argv[1]}" in runtime, "runtime mismatch")
    print("CONTAINER", arch, "RID linux-" + sys.argv[1], "UID", execute("id", "-u"))
    time.sleep(5)
    # Read only the server process. Shell probes run in separate processes.
    samples = []
    for i in range(31):
        if i:
            time.sleep(1)
        stat = execute("cat", "/proc/1/stat").rsplit(")", 1)[1].split()
        samples.append((time.monotonic(), int(stat[11]) + int(stat[12]),
                        int(stat[21]) * os.sysconf("SC_PAGE_SIZE") / 2**20))
    t, ticks, rss = zip(*samples)
    duration = t[-1] - t[0]
    cpu = 100 * (ticks[-1] - ticks[0]) / os.sysconf("SC_CLK_TCK") / duration
    print(f"IDLE seconds={duration:.2f} cpu_one_core_pct={cpu:.3f} "
          f"rss_MiB_mean={statistics.mean(rss):.2f} min={min(rss):.2f} max={max(rss):.2f}")
    return cid


def snapshot(path):
    # In memory only. Never write account data or archive contents to Actions logs.
    return subprocess.run([*qa.compose, "exec", "-T", "server", "tar", "--exclude=./backups",
                           "-cf", "-", "-C", path, "."], cwd=qa.root, capture_output=True,
                          check=True, timeout=30).stdout


def records(archive):
    data = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for item in tar:
            if not item.isfile():
                continue
            name = item.name.removeprefix("./")
            require(".rejected" not in name and not name.endswith(".tmp"), "unexpected save debris")
            if name.endswith(".json"):
                data[name] = json.load(tar.extractfile(item))
    return data


def verify(expected, account, character):
    current = records(snapshot("saves"))
    require(current.keys() == expected.keys(), "save file set changed")
    require(current["world.json"] == expected["world.json"], "world differs")
    player = "players/" + character + ".json"
    require(current[player] == expected[player], "player differs")
    key = "ids/" + account.replace("-", "") + ".json"
    for field in ("Id", "EntityIds", "PinHash", "PinSalt", "Banned"):
        require(current[key][field] == expected[key][field], "account differs")
    print("PASS JSON integrity, file set, world, player and account fields", len(current), "files")


def validate():
    first = measure()
    pin = str(secrets.randbelow(90000000) + 10000000)
    account = json.loads(check("account", "\n" + pin + "\n"))["id"]
    check("create")
    before = login(account, pin)
    require(len(before) == 1, "expected one character")
    character = before[0][0]
    stop(first)
    second = start()
    require(first != second, "container not recreated")
    # Use the server's own BackupOnStartup snapshot after the graceful save.
    path = execute("sh", "-ec", 'ls -1dt saves/backups/single-* | head -1')
    backup = snapshot(path)
    expected = records(backup)
    require(expected["world.json"]["Artifacts"] and expected["players/" + character + ".json"]["EntityId"] == character,
            "incomplete startup backup")
    verify(expected, account, character)
    require(login(account, pin) == before, "login after SIGTERM")
    print("PASS SIGTERM, recreation and startup backup")
    run("docker", "kill", "--signal=KILL", second)
    require(run("docker", "wait", second) == "137", "not SIGKILL")
    third = start()
    verify(expected, account, character)
    require(login(account, pin) == before, "login after SIGKILL")
    print("PASS SIGKILL exit 137 and restart after acknowledged login")
    stop(third)
    # Restore into a fresh project. Keep the original volume until validation finishes.
    original = qa.compose
    qa.compose = [*original[:3], "restore" + secrets.token_hex(8), *original[4:]]
    try:
        subprocess.run([*qa.compose, "run", "--rm", "--no-deps", "-T", "--entrypoint", "tar",
                        "server", "-xf", "-", "-C", "saves"], cwd=qa.root, input=backup,
                       check=True, timeout=60)
        restored = start()
        verify(expected, account, character)
        require(login(account, pin) == before, "restore login failed")
        print("PASS restore to independent volume and authenticated login")
        # Characterize the known radius mismatch separately from the recovery assertions.
        try:
            output = check("chunk")
        except subprocess.CalledProcessError as error:
            output = error.stdout
            if error.returncode != 1 or "== chunk-check: ผ่าน 3 · ตก 9 ==" not in output:
                raise
            print("::warning::ChunkStreamCheck failed at default range 2 (known baseline)")
        print("DEFAULT", next(line for line in output.splitlines() if line.startswith("== chunk-check:")))
        # Only the throwaway restore project's config is touched.
        execute("sed", "-i", 's/"ChunkSendRange": 2/"ChunkSendRange": 1/', "config/config.json")
        stop(restored)
        narrow = start()
        output = check("chunk")
        print("RANGE1", next(line for line in output.splitlines() if line.startswith("== chunk-check:")))
        stop(narrow)
    finally:
        run(*qa.compose, "down", "--volumes")
        qa.compose = original


if __name__ == "__main__":
    try:
        validate()
    finally:
        run(*qa.compose, "down", "--volumes")
