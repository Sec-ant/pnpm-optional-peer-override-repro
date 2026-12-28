# Strict peer validation depends on the package store

An offline install passes with an empty store and fails with `ERR_PNPM_PEER_DEP_ISSUES` after adding just `follow-redirects@1.15.9` to the store. Both runs start with the same lockfile and bind `debug@4.4.1`.

## Reproduce

Use pnpm 12.31.0 in a fresh clone without `node_modules`. The first two pnpm commands use the public npm registry. They create a lockfile, populate the shared registry metadata cache and add one package to `.warm`.

```sh
git clone https://github.com/Sec-ant/pnpm-optional-peer-override-repro.git
cd pnpm-optional-peer-override-repro
pnpm install --lockfile-only --ignore-scripts --store-dir .cold
pnpm store add follow-redirects@1.15.9 --store-dir .warm
cp pnpm-lock.yaml seed.yaml
```

Run the same strict check with each store. Only `--store-dir` changes. The first command succeeds. The second exits with code 1. Both leave the lockfile identical to `seed.yaml`.

```sh
pnpm install --offline --lockfile-only --ignore-scripts --no-prefer-frozen-lockfile --strict-peer-dependencies --store-dir .cold
pnpm install --offline --lockfile-only --ignore-scripts --no-prefer-frozen-lockfile --strict-peer-dependencies --store-dir .warm
```

## Inspect the lockfile

Repeat without strict mode. The first diff is empty. The second shows a single changed line under `follow-redirects@1.15.9` in `packages`.

```sh
pnpm install --offline --lockfile-only --ignore-scripts --no-prefer-frozen-lockfile --store-dir .cold
diff -u seed.yaml pnpm-lock.yaml
pnpm install --offline --lockfile-only --ignore-scripts --no-prefer-frozen-lockfile --store-dir .warm
diff -u seed.yaml pnpm-lock.yaml
```

```diff
     peerDependencies:
-      debug: '*'
+      debug: 4.4.3
     peerDependenciesMeta:
```

| Store | Peer range | Resolved debug | Strict exit code |
| --- | --- | --- | ---: |
| `.cold` | `*` | `4.4.1` | 0 |
| `.warm` | `4.4.3` | `4.4.1` | 1 |

## Expected behavior

The package store should not affect the peer range or strict validation when the manifests, settings, registry metadata and starting lockfile are identical.

[The published manifest](https://registry.npmjs.org/follow-redirects/1.15.9) marks `debug` optional in `peerDependenciesMeta` without specifying a range in `peerDependencies`. This [workspace](pnpm-workspace.yaml) sets `minimumReleaseAge: 0` and overrides `follow-redirects@1>debug` to `4.4.3`. Omitting the starting lockfile or restoring the default release age makes both strict checks pass on 12.31.0.
