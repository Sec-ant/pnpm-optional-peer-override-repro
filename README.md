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

The two store results are in [pnpm/pnpm#19391](https://github.com/pnpm/pnpm/issues/19391). [PR #19395](https://github.com/pnpm/pnpm/pull/19395) applies the override in both cases.

**Apply a version override to an optional peer declared only in metadata as if its original range were `*`.** Retain its optional flag.

The [resolver](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/resolving-deps-resolver/src/parent_pkg_aliases.rs#L106-L133) supplies that implicit range. The [override pass](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs#L9-L60) handles only removal for these names. On a store hit, [restoring the locked peer declarations](https://github.com/pnpm/pnpm/blob/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8/pnpm/crates/resolving-npm-resolver/src/npm_resolver/store_peek.rs#L294-L307) makes the range visible to the ordinary override path.

The patch uses the same test for the fast path and the manifest rewrite. It sends matched metadata-only peers through the existing peer override rules, including range validation and removal. It supplies the missing range even if `peerDependencies` is `null`. The change applies to the in-memory manifest used by the resolver.

With the patch, both stores wrote `4.4.3` and kept `debug@4.4.1` bound. Both strict checks failed with `ERR_PNPM_PEER_DEP_ISSUES`, including when starting with an existing `*` range. With `debug@4.4.3` both passed. I also checked that a removal override still removed the peer and an unmatched selector left its range alone.

<details>
<summary>View the patch and regression tests</summary>

This diff matches [`af8b54caa6`](https://github.com/pnpm/pnpm/commit/af8b54caa623584bbeb510f214f7c0da597281f6) against [`b5cc546161`](https://github.com/pnpm/pnpm/commit/b5cc5461612fcf75c9e6cb286a670fa4fb19f0d8). To check it against that base, save it as `05-optional-peer.patch` with a final newline and run `git apply --check 05-optional-peer.patch`.

```diff
diff --git a/.changeset/implicit-optional-peer-override.md b/.changeset/implicit-optional-peer-override.md
new file mode 100644
index 0000000000..28346adcc7
--- /dev/null
+++ b/.changeset/implicit-optional-peer-override.md
@@ -0,0 +1,5 @@
+---
+"pnpm": patch
+---
+
+Fixed `pnpm install` ignoring version overrides for optional peers declared only in `peerDependenciesMeta` when the package was missing from the store [#19391](https://github.com/pnpm/pnpm/issues/19391).
diff --git a/pnpm/crates/cli/tests/suite/override_selectors.rs b/pnpm/crates/cli/tests/suite/override_selectors.rs
index b832442ba7..9b54572716 100644
--- a/pnpm/crates/cli/tests/suite/override_selectors.rs
+++ b/pnpm/crates/cli/tests/suite/override_selectors.rs
@@ -4,6 +4,7 @@
 use crate::_utils::{
     pnpm_in,
     read_lockfile,
+    write_manifest_value,
 };
 use assert_cmd::prelude::*;
 use command_extra::CommandExtra;
@@ -33,6 +34,68 @@ fn extend_workspace_yaml(workspace: &Path, block: &str) {
     fs::write(&path, yaml).expect("update pnpm-workspace.yaml");
 }

+#[test]
+fn an_override_of_a_metadata_only_peer_is_independent_of_store_contents() {
+    const PARENT: &str = "@pnpm.e2e/abc-optional-peers-meta-only";
+    const PEER: &str = "@pnpm.e2e/peer-c";
+    let CommandTempCwd { root, workspace, npmrc_info, .. } =
+        CommandTempCwd::init().add_mocked_registry();
+    write_manifest_value(
+        &workspace,
+        &serde_json::json!({
+            "dependencies": {
+                PARENT: "1.0.0",
+                "@pnpm.e2e/peer-a": "1.0.0",
+                PEER: "1.0.0",
+            },
+        }),
+    );
+    extend_workspace_yaml(
+        &workspace,
+        &format!("minimumReleaseAge: 0\noverrides:\n  '{PARENT}@1>{PEER}': 2.0.0\n"),
+    );
+    pnpm_in(&workspace)
+        .with_args(["install", "--lockfile-only"])
+        .assert()
+        .success();
+    pnpm_in(&workspace)
+        .with_args(["store", "add", &format!("{PARENT}@1.0.0"), "--store-dir", ".warm"])
+        .assert()
+        .success();
+
+    let path = workspace.join(Lockfile::FILE_NAME);
+    let seed = fs::read(&path).unwrap();
+    for store in [".cold", ".warm"] {
+        let flags = [
+            "install",
+            "--offline",
+            "--lockfile-only",
+            "--no-prefer-frozen-lockfile",
+            "--store-dir",
+            store,
+        ];
+        fs::write(&path, &seed).unwrap();
+        let output = pnpm_in(&workspace)
+            .with_args(flags)
+            .with_arg("--strict-peer-dependencies")
+            .assert()
+            .failure();
+        let stderr = String::from_utf8_lossy(&output.get_output().stderr);
+        assert!(stderr.contains("ERR_PNPM_PEER_DEP_ISSUES") && stderr.contains(PEER), "{stderr}");
+
+        pnpm_in(&workspace)
+            .with_args(flags)
+            .assert()
+            .success();
+        let locked = read_lockfile(&path);
+        let key: PackageKey = format!("{PARENT}@1.0.0").parse().unwrap();
+        let package = &locked.packages.as_ref().unwrap()[&key];
+        assert_eq!(package.peer_dependencies.as_ref().unwrap()[PEER], "2.0.0");
+        assert!(package.peer_dependencies_meta.as_ref().unwrap()[PEER].optional);
+    }
+    drop((root, npmrc_info));
+}
+
 #[test]
 fn peer_pseudo_selector_and_package_extensions_replace_peer_with_direct_dependency() {
     let CommandTempCwd {
diff --git a/pnpm/crates/package-manager/src/overrides.rs b/pnpm/crates/package-manager/src/overrides.rs
index a6682913c1..f4e7151b8e 100644
--- a/pnpm/crates/package-manager/src/overrides.rs
+++ b/pnpm/crates/package-manager/src/overrides.rs
@@ -254,7 +254,6 @@ impl VersionsOverrider {
             self.override_group(manifest, walk, &applicable_parent_scoped, manifest_dir);
         }
         self.override_peer_group(manifest, &applicable_parent_scoped, manifest_dir);
-        self.remove_meta_only_peers(manifest, &applicable_parent_scoped);
     }

     /// Apply overrides to the shared manifest value of a dependency the
@@ -289,7 +288,10 @@ impl VersionsOverrider {
         .iter()
         .copied()
         .any(|group| self.group_has_override(value, group, &applicable_parent_scoped))
-            || self.has_meta_only_peer_removal(value, &applicable_parent_scoped)
+            || self
+                .overridden_meta_only_peers(value, &applicable_parent_scoped)
+                .next()
+                .is_some()
     }

     fn group_has_override(
@@ -393,7 +395,7 @@ impl VersionsOverrider {
         applicable_parent_scoped: &[&ResolvedOverride],
         manifest_dir: Option<&Path>,
     ) {
-        let entries: Vec<(String, String)> = value
+        let mut entries: Vec<(String, String)> = value
             .get("peerDependencies")
             .and_then(Value::as_object)
             .map(|map| {
@@ -406,6 +408,10 @@ impl VersionsOverrider {
             })
             .unwrap_or_default();

+        entries.extend(
+            self.overridden_meta_only_peers(value, applicable_parent_scoped)
+                .map(|name| (name.to_string(), "*".to_string())),
+        );
         for (name, spec) in entries {
             self.override_peer_entry(value, applicable_parent_scoped, manifest_dir, name, &spec);
         }
@@ -545,12 +551,12 @@ fn remove_duplicate_regular_dependencies(value: &mut Value, removed_optionals: &
     }
 }

-/// Rewrite a peer's range, as long as the manifest still declares a
-/// `peerDependencies` object.
 fn insert_peer_dependency(value: &mut Value, name: String, spec: String) {
-    if let Some(peers) = value.get_mut("peerDependencies").and_then(Value::as_object_mut) {
-        peers.insert(name, Value::String(spec));
+    let peers = &mut value["peerDependencies"];
+    if !peers.is_object() {
+        *peers = Value::Object(serde_json::Map::new());
     }
+    peers[name] = Value::String(spec);
 }

 fn remove_peer_dependency(value: &mut Value, name: &str) {
diff --git a/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs b/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
index 2d2fabfb63..f901c0197c 100644
--- a/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
+++ b/pnpm/crates/package-manager/src/overrides/meta_only_peers.rs
@@ -1,60 +1,36 @@
 use super::{
     ResolvedOverride,
     VersionsOverrider,
-    remove_peer_dependency,
 };
 use pnpm_package_manifest::DependencyGroup;
 use serde_json::Value;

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
+                let optional = meta
+                    .get("optional")
+                    .and_then(Value::as_bool)
+                    .unwrap_or(false);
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
diff --git a/pnpm/crates/package-manager/src/overrides/tests.rs b/pnpm/crates/package-manager/src/overrides/tests.rs
index 8c8885780a..b8f06de1b9 100644
--- a/pnpm/crates/package-manager/src/overrides/tests.rs
+++ b/pnpm/crates/package-manager/src/overrides/tests.rs
@@ -373,6 +373,31 @@ fn dash_override_deletes_optional_peer_metadata() {
     }
 }

+#[test]
+fn a_version_override_supplies_a_range_for_an_implicit_optional_peer() {
+    let overrides = parsed(&[("parent@1>debug", "4.4.3")]);
+    let overrider = VersionsOverrider::new(&overrides, Path::new("/workspace"));
+    let metadata = json!({
+        "debug": { "optional": true },
+        "other": { "optional": true },
+    });
+    for peers in [None, Some(Value::Null), Some(json!([]))] {
+        let mut manifest = json!({
+            "name": "parent",
+            "version": "1.0.0",
+            "peerDependenciesMeta": metadata,
+        });
+        if let Some(peers) = peers {
+            manifest["peerDependencies"] = peers;
+        }
+        let updated = overrider.apply_to_arc(std::sync::Arc::new(manifest), None);
+
+        dbg!(&updated);
+        assert_eq!(updated["peerDependencies"], json!({ "debug": "4.4.3" }));
+        assert_eq!(updated["peerDependenciesMeta"], metadata);
+    }
+}
+
 #[test]
 fn dash_override_deletes_an_optional_peer_declared_only_in_metadata() {
     for selector in ["unwanted-peer", "my-app>unwanted-peer"] {
```

</details>
