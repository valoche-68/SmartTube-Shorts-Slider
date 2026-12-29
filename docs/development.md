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

Each stable tag includes the media patch and public submodule references. On `main`, `fork/apply_media_patch.py` checks the `MediaServiceCore` commit against `fork/config.json`. On a published tag, it validates the stable channel, media commit and patch digest against `fork/build.json`. You can run the script again without applying the patch twice.

The development base is SmartTube `33.07s`. Next-Short preparation starts with the last successful playback client in a separate context. Recovery attempts stay local to the current video. If a tag up to `v32.99-stable-slider` rejects its own submodule, verify `fork/build.json` and apply the media patch bundled with that tag.

## Development

Install JDK 17 (required by Gradle 7.5; newer JDKs such as JDK 21 are not supported), Android SDK 34, build-tools 30.0.3 and NDK 21.0.6113669 (optional for local debug builds, which only warn on native library stripping, required for release builds). Configure `local.properties` or `ANDROID_HOME`. Never commit `keystore.properties`, a key or a password. Enable the local hook and run checks with:

```sh
git config core.hooksPath .githooks
python3 .github/scripts/check_sensitive_files.py
python3 -m unittest discover -s tools/tests -v
bash gradlew --init-script .github/scripts/sabr-tests.gradle :common:testStstableDebugUnitTest \
  :youtubeapi:testStstableDebugUnitTest --tests '*ShortsIdentityTest' \
  --tests '*DashInfoBaseTest' --tests '*DashInfoSabrTest' --tests '*EndScreenElementTest' \
  --tests '*VideoInfoSabrOnlyTest' --tests '*MediaItemFormatInfoImplTest' --tests '*SearchCallRetryTest' \
  --tests '*YouTubeMPDBuilderDurationTest' --tests '*ContinuationSkipperTest' \
  :exoplayer-library-sabr:testStstableDebugUnitTest
```

The common, video and SABR modules use Robolectric 4.11.1 on JDK 17. This command runs the complete common and SABR test suites. For the video module it selects tests with local fixtures so the build is independent of accounts and online videos.

After changing the application or submodule, run `python3 fork/update_patches.py`, then review `fork/shorts.patch` and `fork/mediaservice.patch`; explicitly **increment the release revision** in `fork/config.json` when publishing a hotfix on an already published official version (keep the same revision if you intend to target only the next official version). Application patch generation uses an explicit list of public files. Do not make general video-engine changes without specific validation.

Covered behavior includes preference migration, consistent native preferences, independently hiding the button, deduplicated and cancellable preparation requests, single-use cache entries, expiration and an isolated history context. Navigation tests also check Shorts identity retention, mixed lists without a section playlist, end-of-list behavior and cancellation of late responses. Preparation reuses the format provider in a separate instance; normal playback keeps its own fallbacks if preparation fails.

## Reproduce a release from the main repository

```sh
python3 .github/scripts/release.py prepare --channel stable --tag 33.07s --folder /new/path/build-stable
python3 .github/scripts/release.py build --channel stable --folder /new/path/build-stable
```

CLI scripts (`release.py`, `install_slider.py`, `configure_shorts.py`) accept `--channel stable` for compatibility and reject other channel values. Preparation requires either the local signing configuration ignored by Git, or the `SIGNING_KEY` (base64), `KEY_STORE_PASSWORD`, `ALIAS` and `KEY_PASSWORD` environment variables. The key must match the configured public fingerprint. After building, APK checks cover the package, internal version, signature, native libraries and compiled update URLs.

Android version codes follow `N * 100 + R`, with `1 ≤ R < 100` and `2449 < versionCode < 2_100_000_000`. For SmartTube `33.07` (code `2497`), revision `7` gives `249707`. The public title is “SmartTube Shorts Slider 33.07 — stable” and the tag is `v33.07-stable-slider`. Published files are immutable. For a hotfix on the same base, increase `revision` in `fork/config.json`. The new release keeps its title and uses a separate tag such as `v33.07-stable-slider.8`.

## GitHub automation

GitHub Actions runs on Linux and Windows only. The Unix tests simulate macOS and Homebrew with local fixtures. They do not validate installation on a real Mac.

GitHub Actions workflows stay on `main`. Tags contain the compiled sources, patches and build scripts. This lets a build publish its tag even if CI changes while the build runs.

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
