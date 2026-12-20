"""Local-only step load on fresh containers. Machine-readable output contains no saves."""
import argparse
import base64
import io
import json
import math
import os
import platform
import subprocess
import tarfile
import time
import zlib
from pathlib import Path

IMAGE = "durango-local:dev"
TEST = "test-client/DurangoTestClient.dll"


def run(*args, timeout=90):
    return subprocess.run(["docker", *args], check=True, capture_output=True,
                          text=True, timeout=timeout).stdout.strip()


def quantile(xs, p):
    return sorted(xs)[math.ceil(len(xs)*p)-1] if xs else 0


def emit(data):
    # Actions logs only, no paid artifact storage. Numeric results, never server log lines.
    blob = base64.b64encode(zlib.compress(json.dumps(data, separators=(",", ":")).encode())).decode()
    for i in range(0, len(blob), 4000):
        print("CAP6", data["n"], i//4000, blob[i:i+4000], flush=True)


def host_cpu():
    rows = {}
    for line in Path("/proc/stat").read_text().splitlines():
        name, *values = line.split()
        if name.startswith("cpu") and name != "cpu":
            fields = list(map(int, values[:8]))
            rows[name] = [sum(fields), fields[3]+fields[4]]
    return rows


def inspect_saves(cid, n):
    # Read only synthetic state into memory, report counts/bytes exclusively.
    blob = subprocess.run(["docker", "exec", cid, "tar", "--exclude=./backups", "-cf", "-",
                           "-C", "saves", "."], check=True, capture_output=True, timeout=45).stdout
    records = {}
    sizes = []
    debris = 0
    with tarfile.open(fileobj=io.BytesIO(blob)) as files:
        for f in files:
            if not f.isfile():
                continue
            if ".rejected" in f.name or f.name.endswith(".tmp"):
                debris += 1
            if f.name.endswith(".json"):
                records[f.name[2:]] = json.load(files.extractfile(f))
                sizes.append(f.size)
    ids = [d for path, d in records.items() if path.startswith("ids/")]
    linked = [e for d in ids for e in d["EntityIds"]]
    players = {d["EntityId"] for path, d in records.items() if path.startswith("players/")}
    world = records.get("world.json", {})
    good = (not debris and len(ids) == n == len(linked) == len(set(linked))
            and set(linked) == players and world.get("TerrainId") == "ri35te"
            and bool(world.get("Artifacts")) and all(d.get("PinHash") for d in ids))
    return dict(ok=good, jsonFiles=len(sizes), jsonBytes=sum(sizes), maxFile=max(sizes, default=0),
                diskBytes=int(run("exec", cid, "du", "-sB1", "saves").split()[0]),
                ids=len(ids), players=len(players), debris=debris)


def summarize(samples, r):
    data = [s for s in samples if r["start"] <= s["ms"] <= r["end"]]
    if len(data) < 3:
        raise RuntimeError("insufficient server telemetry")
    ticks = [t for s in data[1:] for t in s["ticks"]]
    elapsed = data[-1]["ms"]-data[0]["ms"]
    lat = sum(r["latencyUs"], [])
    sent = sum(r["sent"])
    return dict(tps=len(ticks)*1000/elapsed, cpu=(data[-1]["cpu"]-data[0]["cpu"])*100/elapsed,
                rss=max(s["rss"] for s in data), tick99=quantile([t[0] for t in ticks], .99)/1000,
                req99=quantile(lat, .99)/1000, failed=sent-len(lat), success=len(lat),
                rate=len(lat)*1000/(r["end"]-r["start"]), online=min(s["online"] for s in data))


def scenario(n, args):
    caps = ["--cpus=2", "--memory=4g", "--memory-swap=4g"] if args.limited else []
    # Config overrides apply only in the container's writable layer.
    script = """set -eu
    sed -i -E 's/"MaxOnlinePlayers": [0-9]+/"MaxOnlinePlayers": 110/;s/"MaxPlayersPerIp": [0-9]+/"MaxPlayersPerIp": 110/;s/"AutoSaveSeconds": [0-9]+/"AutoSaveSeconds": 5/' config/config.json
    exec sh entrypoint.sh"""
    cid = run("run", "-d", "--network=none", "--no-healthcheck", "--cap-drop=ALL",
              "--security-opt=no-new-privileges", *caps, "-e", "DURANGO_BENCH=1",
              "--entrypoint", "sh", IMAGE, "-c", script)
    try:
        def ex(*cmd):
            return run("exec", cid, *cmd)
        info = json.loads(run("inspect", cid))[0]["HostConfig"]
        if info["NetworkMode"] != "none" or info["PortBindings"]:
            raise RuntimeError("isolation failed")
        if args.limited and (info["NanoCpus"] != 2000000000 or info["Memory"] != 4*1024**3):
            raise RuntimeError("limits not applied")
        for _ in range(40):
            try:
                ex("dotnet", TEST, "--ready-check")
                break
            except subprocess.CalledProcessError:
                time.sleep(.4)
        else:
            raise RuntimeError("server not ready")
        cg = ex("sh", "-c", "cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/cpuset.cpus.effective 2>/dev/null || true")
        if args.limited and ("4294967296" not in cg or "200000 100000" not in cg):
            raise RuntimeError("2 CPU / 4 GiB cgroup not confirmed")
        before = host_cpu()
        result = subprocess.run(["docker", "run", "--rm", "--network=container:"+cid,
                                 "--cap-drop=ALL", "--no-healthcheck", "--entrypoint", "dotnet",
                                 IMAGE, TEST, "--capacity", str(n), str(args.warm), str(args.seconds),
                                 str(args.repeats)], timeout=360, capture_output=True, text=True)
        after = host_cpu()
        rows = [json.loads(line[6:]) for line in result.stdout.splitlines() if line.startswith("BENCH ")]
        time.sleep(args.recover)
        ex("dotnet", TEST, "--ready-check")
        samples = [json.loads(x) for x in ex("cat", "/tmp/durango-ticks.jsonl").splitlines()]
        saves = inspect_saves(cid, n)
        issues = []
        if result.returncode or len(rows) != args.repeats+1:
            issues.append("incomplete")
        for r in rows:
            if "failure" in r:
                issues.append(r["phase"])
                continue
            if r["round"] == 0:
                continue
            s = r["summary"] = summarize(samples, r)
            print("SUMMARY", n, r["round"], s, "presence", r["seen"], "errors", r["errors"], flush=True)
            if (r["disconnected"] or r["errors"] or s["online"] != n or r["auth"] != n
                or s["tps"] < 108 or s["tick99"] > 50 or s["req99"] > 500
                or s["failed"] > .01*sum(r["sent"]) or s["rate"] < 2.25*n*.9
                or (n > 1 and r["seen"] < n) or s["rss"] > 3.6*1024**3):
                issues.append("threshold")
        if not saves["ok"] or samples[-1]["online"]:
            issues.append("recovery")
        data = dict(n=n, limited=args.limited, arch=platform.machine(), cores=os.cpu_count(),
                    hostMem=Path("/proc/meminfo").read_text().splitlines()[0], cgroup=cg,
                    hostCpu=[before,after], samples=samples, rows=rows, saves=saves,
                    exit=result.returncode, issues=issues)
        emit(data)
        print("RESULT", n, issues or "stable", saves, flush=True)
        return not issues
    finally:
        run("stop", "-t", "45", cid)
        run("rm", "-v", cid)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--limited", action="store_true")
    parser.add_argument("--levels", nargs="+", type=int, default=[0,5,10,25,50,100])
    parser.add_argument("--warm", type=int, default=6)
    parser.add_argument("--seconds", type=int, default=12)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--recover", type=int, default=10)
    args = parser.parse_args()
    if not 0 <= min(args.levels) <= max(args.levels) <= 100 or sorted(set(args.levels)) != args.levels:
        parser.error("levels must increase from 0 to at most 100")
    for n in args.levels:
        if not scenario(n, args):
            print("::warning::Escalation stopped at", n)
            break
