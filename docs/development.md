# Build and maintenance

[Home](../README.md) · **English** · [Français](development.fr.md)

## Repository layout

`main` contains the fork’s development code, documentation, ADB installer, experimental official-settings tool and automation. Shorts Slider publishes the stable channel only; published APKs are built in a separate checkout of the exact official stable tag and never arbitrarily label code from `master`.

- `fork/config.json`: upstream repository, comparison base, fork revision and expected public certificate fingerprint.
- `fork/shorts.patch`: application changes and tests.
- `fork/mediaservice.patch`: isolated next-Short preparation for the pinned official stable `MediaServiceCore` submodule.
- `fork/build.json` in each published tag: build provenance. The release’s `build-info.json` adds the final source commit and APK hashes.

The tag’s media submodule stays pinned to the official commit. Apply its public patch before compiling:

```sh
git submodule update --init --recursive
python3 fork/apply_media_patch.py
```

The media patch is included in every published stable tag; there is no dependency on a private submodule commit. On `main` (without `fork/build.json`), the local script verifies `MediaServiceCore` against `media_base_commit` in `fork/config.json`, rejects unknown commits and applies `fork/mediaservice.patch` idempotently. On a published stable tag checkout, it reads `fork/build.json` (`channel`, `media_commit` and `patch_sha256`), verifies that the fork patch digest and the pinned `MediaServiceCore` submodule match the build metadata (including older stable tags that retain their original metadata), and applies `fork/mediaservice.patch` idempotently—even when the tag’s official media commit has advanced beyond `main`’s development base in `fork/config.json` (for example `v32.99-stable-slider` while `main` stays on `32.97`). Uninitialized submodules, non-stable metadata, mismatched pins or inconsistent metadata are rejected before modifying any file.

Already-published immutable stable tags created before this script update (such as earlier stable tags through `v32.99-stable-slider` when their media commit differs from `fork/config.json`) still bundle the earlier script; to build those older stable tags locally, apply the tag’s `fork/mediaservice.patch` inside `MediaServiceCore` after checking `fork/build.json`, or run the updated `fork/apply_media_patch.py` from `main`. On `main`, `fork/mediaservice.patch` retains isolated next-Short preparation and the upstream client-selection API on the current development base (`32.97`).

## Development

Install JDK 17 (required by Gradle 7.5; newer JDKs such as JDK 21 are not supported), Android SDK 34, build-tools 30.0.3 and NDK 21.0.6113669 (optional for local debug builds, which only warn on native library stripping, required for release builds). Configure `local.properties` or `ANDROID_HOME`. Never commit `keystore.properties`, a key or a password. Enable the local hook and run checks with:

```sh
git config core.hooksPath .githooks
python3 .github/scripts/check_sensitive_files.py
python3 -m unittest discover -s tools/tests -v
bash gradlew --init-script .github/scripts/sabr-tests.gradle :common:testStstableDebugUnitTest \
  --tests '*ShortsPreferencesTest' --tests '*NextVideoPreloaderTest' --tests '*PlaybackNonceIsolationTest' \
  --tests '*VideoShortsClassificationTest' --tests '*ShortsNavigationTest' --tests '*SuggestionsControllerTest' \
  --tests '*PreparationStrategyTest' --tests '*ShortsPreparationLifecycleTest' \
  :youtubeapi:testStstableDebugUnitTest --tests '*ShortsIdentityTest' \
  :exoplayer-library-sabr:testStstableDebugUnitTest
```

The common module pins Robolectric to 4.11.1 for these tests under JDK 17; the previous 4.6.1 version cannot instrument Java 17 classes.

After changing the application or submodule, run `python3 fork/update_patches.py`, then review `fork/shorts.patch` and `fork/mediaservice.patch`; explicitly **increment the release revision** in `fork/config.json` when publishing a hotfix on an already published official version (keep the same revision if you intend to target only the next official version). Application patch generation uses an explicit list of public files. Do not make general video-engine changes without specific validation.

Covered behavior includes preference migration, consistent native preferences, independently hiding the button, deduplicated and cancellable preparation requests, single-use cache entries, expiration and an isolated history context. Navigation tests also check Shorts identity retention, mixed lists without a section playlist, end-of-list behavior and cancellation of late responses. Preparation reuses the format provider in a separate instance; normal playback keeps its own fallbacks if preparation fails.

## Reproduce a release from the main repository

```sh
python3 .github/scripts/release.py prepare --channel stable --tag 32.99s --folder /new/path/build-stable
python3 .github/scripts/release.py build --channel stable --folder /new/path/build-stable
```

CLI scripts (`release.py`, `install_slider.py`, `configure_shorts.py`) accept `--channel stable` for compatibility and reject other channel values. Preparation requires either the local signing configuration ignored by Git, or the `SIGNING_KEY` (base64), `KEY_STORE_PASSWORD`, `ALIAS` and `KEY_PASSWORD` environment variables. The key must match the configured public fingerprint. After building, APK checks cover the package, internal version, signature, native libraries and compiled update URLs.

An official version code `N` and fork revision `R` produce `N * 100 + R`, with `1 ≤ R < 100` and `2449 < versionCode < 2_100_000_000`. For example, official `32.99` (`2489`) and revision `7` produce `248907`, while `main`’s comparison base in `fork/config.json` may remain on an earlier base (`32.97` / `2487`) as long as the reviewed patches apply cleanly and pass validation. The standard public tag is `v32.99-stable-slider`. The revision remains in internal APK metadata for updates; it does not appear in the standard tag, download filenames or release presentation. The visible title remains “SmartTube Shorts Slider 32.99 — stable”. Never replace binaries for an already published tag. To publish a hotfix on an already published official version, explicitly increment `revision` in `fork/config.json`: `release.py` keeps the visible title unchanged and publishes under the technical tag `v<version>-stable-slider.<R>` (for example `v32.99-stable-slider.8`) once the base tag is already published. To target only the next official version, `revision` may be kept unchanged.

## GitHub automation

GitHub Actions runs on Linux and Windows only. The Unix tests simulate macOS and Homebrew with local fixtures. They do not validate installation on a real Mac.

The `release-shorts-slider.yml` workflow runs every six hours or manually (with only the `retry` input; there is no `channel` input). It checks official stable releases, ignores announcements, drafts, prereleases and aliases, selects the exact official stable tag, initializes submodules, applies patches, runs tests and builds stable APKs. `CI.yml` validates Python tests, launcher help, sensitive files and the stable Android app, with an optional manual `build_install_apk` mode to build signed stable APKs without publishing. Signing secrets do not appear in interpolated commands or published files.

Publication uses a draft whose files are downloaded and compared before it becomes public. The tag points to the compiled source commit. OTA metadata changes only after verified publication. The stable manifest (`smarttube_stable.json`) is also available under the `smarttube_stable2.json` alias.

The `.github/release-state.json` file on `main` records stable results by channel, official commit and patch digest. No separate automation branch is needed. An identical failure is skipped on later runs. To retry, run manually with `retry=true`. When the patch digest changes without incrementing `revision` while the same official base and revision are already proved published via state, scheduled runs and default manual runs (`retry=false`) skip publication (waiting for the next official version), whereas a manual run with `retry=true` remains strict and refuses instead of replacing a published tag or publishing an ambiguous revision. If an upload response is lost, existing files are reconciled by name and bytes, then missing files are uploaded. The complete set is required before publication.

After an interruption, keep the draft and its tag. Read uploaded files with `gh release view`, which supports drafts. A rerun can reuse `release-build/stable` after checking sources, signatures and architectures. If the runner is gone, it rebuilds from the existing tag’s exact commit after verifying provenance and submodules; the tag and application code remain unchanged. An incomplete local build is kept for inspection. Already-uploaded files must match the rebuilt bytes; any mismatch blocks resumption. No draft or tag is automatically deleted. Published APKs are not replaced. Verified release files are also kept for 30 days as GitHub Actions artifacts, including after failure, without private signing material. A metadata-publication failure can be repaired by a rerun that verifies the existing release’s sources. An uncertain state-write response is checked by rereading, with at most three attempts; a different concurrent state is preserved. Before writing OTA metadata, each publication fast-forwards to the latest `main` commits to retain any state recorded concurrently. A change limited to the state file does not rerun Android validation.

Test reports are kept for 30 days in Actions artifacts. No workflow immediately deletes all logs. VirusTotal is separate from build provenance: if a key is configured, the action scans published stable releases, submits APKs, then adds only links to actual reports.

## Experimental official-settings script

The script is not a validated alternative to the Shorts Slider APK. Reported official-app trials did not reproduce the expected behavior. Synthetic tests validate only preferences and backups; see [this approach’s status](official-settings.md).

Compatibility is explicitly limited to official versions `32.56` (`2446`) and `32.68` (`2458`); newer official versions are rejected until reviewed. Before accepting a new official version, compare its `PlayerTweaksData`, `PlayerData`, `GeneralData`, `AppPrefs` and `SharedPreferencesBase` preferences with the supported versions. Validate encoding, indices, defaults and restoration, then add the version to the script’s compatibility table and documentation. APK automation must not silently expand the script’s compatibility.

## Device validation

Software tests and APK inspection do not replace Fire TV testing. Check updates without uninstalling, preserved preferences, the hidden/visible button, long portrait videos, end-of-list behavior and the script’s backup/edit/restore workflow. Full device validation remains incomplete.

Compare transitions with preparation enabled and disabled on the same device and network; report the procedure and measurements before making numerical claims. Do not publish logs containing signed stream URLs, accounts or tokens.

The [Shorts transition diagnostic](shorts-performance-diagnostic.md) documents the limits of existing logs and preparation-lifecycle fixes.
