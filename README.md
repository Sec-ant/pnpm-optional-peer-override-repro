# Strict peer validation depends on the package store

An offline install passes with an empty store and fails with `ERR_PNPM_PEER_DEP_ISSUES` after adding just `follow-redirects@1.15.9` to the store. Both runs start with the same lockfile and bind `debug@4.4.1`.

You can [declare the missing range explicitly](#workaround-on-pnpm-12) or [try the patch for implicit peer ranges](#proposed-fix).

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

## Workaround on pnpm 12

Make the implicit peer range explicit before applying the existing override. Add this block to [pnpm-workspace.yaml](pnpm-workspace.yaml) before generating the lockfile.

```diff
 overrides:
   'follow-redirects@1>debug': 4.4.3
+packageExtensions:
+  'follow-redirects@1.15.9':
+    peerDependencies:
+      debug: '*'
```

With `debug@4.4.1`, both strict checks now reject the mismatch. To make both pass while keeping the override, also change the direct dependency in [package.json](package.json) to `4.4.3` and regenerate the lockfile. Changing only the installed version made both checks pass but left the peer ranges different. I verified these combinations on 12.30.0, 12.30.1 and 12.31.0.

## Proposed fix

**Apply a version override to an optional peer declared only in metadata as if its original range were `*`.** Retain its optional flag.

The [resolver](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/resolving-deps-resolver/src/parent_pkg_aliases.rs#L106-L133) supplies that implicit range. The [override pass](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs#L9-L60) handles only removal for these names. On a store hit, [restoring the locked peer declarations](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/resolving-npm-resolver/src/npm_resolver/store_peek.rs#L294-L307) makes the range visible to the ordinary override path.

The patch uses the same test for the fast path and the manifest rewrite. It sends matched metadata-only peers through the existing peer override rules, including range validation and removal. It changes the in-memory manifest used by the resolver.

With the patch, both stores wrote `4.4.3` and kept `debug@4.4.1` bound. Both strict checks failed with `ERR_PNPM_PEER_DEP_ISSUES`, including when starting with an existing `*` range. With `debug@4.4.3` both passed. I also checked that a removal override still removed the peer and an unmatched selector left its range alone.

<details>
<summary>View the candidate patch for pnpm</summary>

This is a candidate source change for [pnpm/pnpm at `b5cc546161`](https://github.com/pnpm/pnpm/commit/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8). To inspect it in that checkout, save the diff with a final newline as `05-optional-peer.patch` and run `git apply --check 05-optional-peer.patch`.

```diff
diff --git a/pnpm/crates/package-manager/src/overrides.rs b/pnpm/crates/package-manager/src/overrides.rs
index a6682913c1..53694a2d14 100644
--- a/pnpm/crates/package-manager/src/overrides.rs
+++ b/pnpm/crates/package-manager/src/overrides.rs
@@ -256,3 +256,2 @@ impl VersionsOverrider {
         self.override_peer_group(manifest, &applicable_parent_scoped, manifest_dir);
-        self.remove_meta_only_peers(manifest, &applicable_parent_scoped);
     }
@@ -291,3 +290,5 @@ impl VersionsOverrider {
         .any(|group| self.group_has_override(value, group, &applicable_parent_scoped))
-            || self.has_meta_only_peer_removal(value, &applicable_parent_scoped)
+            || self.overridden_meta_only_peers(value, &applicable_parent_scoped)
+                .next()
+                .is_some()
     }
@@ -395,3 +396,3 @@ impl VersionsOverrider {
     ) {
-        let entries: Vec<(String, String)> = value
+        let mut entries: Vec<(String, String)> = value
             .get("peerDependencies")
@@ -408,2 +409,6 @@ impl VersionsOverrider {

+        entries.extend(
+            self.overridden_meta_only_peers(value, applicable_parent_scoped)
+                .map(|name| (name.to_string(), "*".to_string())),
+        );
         for (name, spec) in entries {
@@ -547,5 +552,6 @@ fn remove_duplicate_regular_dependencies(value: &mut Value, removed_optionals: &

-/// Rewrite a peer's range, as long as the manifest still declares a
-/// `peerDependencies` object.
 fn insert_peer_dependency(value: &mut Value, name: String, spec: String) {
+    if value.get("peerDependencies").is_none() {
+        value["peerDependencies"] = Value::Object(serde_json::Map::new());
+    }
     if let Some(peers) = value.get_mut("peerDependencies").and_then(Value::as_object_mut) {
diff --git a/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs b/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
index 2d2fabfb63..d8e52acc78 100644
--- a/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
+++ b/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
@@ -3,3 +3,2 @@ use super::{
     VersionsOverrider,
-    remove_peer_dependency,
 };
@@ -9,52 +8,26 @@ use serde_json::Value;
 impl VersionsOverrider {
-    pub(super) fn remove_meta_only_peers(
+    /// Optional peers without a declared range resolve as "*".
+    pub(super) fn overridden_meta_only_peers<'a>(
         &self,
-        value: &mut Value,
+        value: &'a Value,
         applicable_parent_scoped: &[&ResolvedOverride],
-    ) {
-        let mut removed = Vec::new();
-        for name in meta_only_peer_names(value) {
-            let Some(choice) = self.choose_override_with_ties(
-                Some(DependencyGroup::Peer),
-                applicable_parent_scoped,
-                name,
-                "*",
-            ) else {
-                continue;
-            };
-            if choice.chosen.inner.new_bare_specifier == "-" {
-                self.record_applied(&choice);
-                removed.push(name.to_string());
-            }
-        }
-        for name in removed {
-            remove_peer_dependency(value, &name);
-        }
-    }
-
-    pub(super) fn has_meta_only_peer_removal(
-        &self,
-        value: &Value,
-        applicable_parent_scoped: &[&ResolvedOverride],
-    ) -> bool {
-        meta_only_peer_names(value).any(|name| self.is_removed_peer(applicable_parent_scoped, name))
-    }
-
-    fn is_removed_peer(&self, applicable_parent_scoped: &[&ResolvedOverride], name: &str) -> bool {
-        self.choose_override(Some(DependencyGroup::Peer), applicable_parent_scoped, name, "*")
-            .is_some_and(|chosen| chosen.inner.new_bare_specifier == "-")
+    ) -> impl Iterator<Item = &'a str> {
+        let peers = value.get("peerDependencies").and_then(Value::as_object);
+        value
+            .get("peerDependenciesMeta")
+            .and_then(Value::as_object)
+            .into_iter()
+            .flatten()
+            .filter(move |(name, _)| !peers.is_some_and(|ranges| ranges.contains_key(*name)))
+            .filter_map(move |(name, meta)| {
+                let rule = self.choose_override(
+                    Some(DependencyGroup::Peer),
+                    applicable_parent_scoped,
+                    name,
+                    "*",
+                )?;
+                let optional = meta.get("optional").and_then(Value::as_bool) == Some(true);
+                (optional || rule.inner.new_bare_specifier == "-").then_some(name.as_str())
+            })
     }
 }
-
-/// The `peerDependenciesMeta` names that `peerDependencies` does not
-/// declare. The resolver treats such an entry as an optional `"*"` peer.
-fn meta_only_peer_names(value: &Value) -> impl Iterator<Item = &str> {
-    let peers = value.get("peerDependencies").and_then(Value::as_object);
-    value
-        .get("peerDependenciesMeta")
-        .and_then(Value::as_object)
-        .into_iter()
-        .flat_map(|meta| meta.keys())
-        .filter(move |name| !peers.is_some_and(|declared| declared.contains_key(*name)))
-        .map(String::as_str)
-}
```

</details>
