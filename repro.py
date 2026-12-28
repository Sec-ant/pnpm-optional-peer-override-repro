#!/usr/bin/env python3
"""Compare a metadata-only peer override with an empty and a populated pnpm store."""

import argparse
import difflib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def reproduce(pnpm, root):
    env = {k: v for k, v in os.environ.items() if k.lower() in {
        "path", "lang", "http_proxy", "https_proxy", "no_proxy", "node_extra_ca_certs"
    }}
    env.update(HOME=str(root), TMPDIR=str(root), XDG_CACHE_HOME=str(root / "cache"),
               XDG_CONFIG_HOME=str(root / "config"), XDG_DATA_HOME=str(root / "data"))
    version = subprocess.check_output([pnpm, "--version"], cwd=root, env=env, text=True)
    print("pnpm", version.strip())

    def install(name, store, initial_lock=None, strict=False):
        project = root / name
        project.mkdir()
        (project / ".npmrc").write_text("registry=https://registry.npmjs.org/\n")
        (project / "package.json").write_text(
            '{"name":"example","private":true,"dependencies":'
            '{"follow-redirects":"1.15.9","debug":"4.4.1"}}\n'
        )
        (project / "pnpm-workspace.yaml").write_text(
            "packages: ['.']\nminimumReleaseAge: 0\noverrides:\n"
            "  'follow-redirects@1>debug': 4.4.3\n"
        )
        lock = project / "pnpm-lock.yaml"
        cmd = [pnpm, "install", "--ignore-scripts", "--no-frozen-lockfile",
               "--store-dir", str(root / store)]
        if initial_lock is not None:
            lock.write_bytes(initial_lock)
            cmd += ["--offline", "--lockfile-only", "--no-prefer-frozen-lockfile"]
        if strict:
            cmd.append("--strict-peer-dependencies")
        result = subprocess.run(cmd, cwd=project, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode and (not strict or "ERR_PNPM_PEER_DEP_ISSUES" not in result.stdout):
            print(result.stdout)
            result.check_returncode()
        if strict:
            print(f"{name} exit code: {result.returncode}")
            if result.returncode:
                print(next(line for line in result.stdout.splitlines()
                           if "ERR_PNPM_PEER_DEP_ISSUES" in line))
            return
        contents = lock.read_bytes()
        snapshots = contents.decode().split("\nsnapshots:\n", 1)[1]
        binding = next(line.strip() for line in snapshots.splitlines()
                       if line.startswith("  follow-redirects@"))
        print(f"{name} snapshot: {binding}")
        return contents

    # Only this install uses the registry. Both comparisons share its metadata cache.
    seed = install("seed", "warm-store")
    cold = install("cold", "cold-store", seed)
    warm = install("warm", "warm-store", seed)
    diff = difflib.unified_diff(cold.decode().splitlines(True), warm.decode().splitlines(True),
                                "cold/pnpm-lock.yaml", "warm/pnpm-lock.yaml", n=1)
    print("".join(diff) or "No lockfile differences.")
    install("cold-strict", "empty-store", seed, strict=True)
    install("warm-strict", "warm-store", seed, strict=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pnpm", nargs="?", default="pnpm")
    executable = shutil.which(parser.parse_args().pnpm)
    if not executable:
        parser.error("pnpm executable not found")
    with tempfile.TemporaryDirectory() as directory:
        reproduce(os.path.abspath(executable), Path(directory))
