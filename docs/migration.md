# Update or migrate to stable

[Home](../README.md) · **English** · [Français](migration.fr.md)

## Update SmartTube Shorts Slider

Download the new stable APK (`org.smarttube.stable`). Check `SHA256SUMS` and the certificate fingerprint in the [user guide](user-guide.md#signing-certificate). Keep a recent backup outside the TV.

An update with the same package ID and signing key installs without uninstalling:

```sh
adb install -r /path/to/APK.apk
```

If Android reports an incompatible signature or a lower version code, stop and identify the installed version. Do not automatically add an uninstall or a downgrade bypass.

## Switching from another package ID to stable

Shorts Slider publishes only the stable package (`org.smarttube.stable`). Switching from an installation that uses another Android package ID installs a separate application: **Android does not automatically transfer settings, history or accounts across different package IDs**.

To carry over settings, create a complete backup in the previous app, copy the ZIP to a PC and check that it is readable, install Shorts Slider stable (`org.smarttube.stable`), then restore the backup through the official interface. Check settings and accounts afterward; some sessions may require signing in again, and account restoration is not guaranteed.

## Official app or debug build

A different signing key prevents a direct update. Shorts Slider uses the official stable package ID (`org.smarttube.stable`): it cannot coexist with official SmartTube stable or a debug build using the same package ID.

1. Identify the currently installed package ID and signing key. The Shorts Slider installer rejects incompatible variants; official settings do not migrate an installation to our APK.
2. If you choose Shorts Slider, create a recent complete backup in the currently installed app.
3. Copy the ZIP to the PC, outside the app’s storage, check that it is readable and keep a copy. Do not assume a backup stored on the TV will survive replacing the app.
4. Download the target stable APK and check its architecture, SHA-256 and signature beforehand.
5. Only after these checks, replace the incompatible `org.smarttube.stable` installation, install the new stable APK and restore the backup through the official interface.
6. Check settings and accounts. Some sessions may require signing in again; account restoration is not guaranteed.

The project does not provide an uninstallation guide or a command that automatically uninstalls your app. Backups may contain session credentials: keep them private.
