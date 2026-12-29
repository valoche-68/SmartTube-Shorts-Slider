# SmartTube Shorts Slider

Our version of SmartTube for navigating Shorts and controlling automatic playback on TV.

**English** · [Français](README.fr.md)

## ▶️ What our APK adds

- **Autoplay button** just before Quality. Turn it on to play the next available Short or off to loop the current one. You can hide the button.
- **Shorts navigation** from Home and other sections. Use ↑ and ↓ or change the shortcuts in settings.
- **Optional preparation** fetches playback details for one upcoming Short in a separate cache.

**New profiles start with all three features enabled.** Updates preserve your choices.

**[Download our stable APK](https://github.com/valoche-68/SmartTube-Shorts-Slider/releases/latest)**

[Using and configuring Shorts Slider →](docs/manual-setup.md) · [Installation and updates →](docs/user-guide.md#downloads-and-upgrades)

## 📲 Install our APK with ADB

Paste the command for your PC. The installer checks for Python and ADB, installs missing tools on supported systems with any required permissions, then guides you through installing the **stable APK** on your TV. It leaves the app closed.

**Linux / macOS — Terminal**

```sh
sh -c 's=$(curl -fsSL https://raw.githubusercontent.com/valoche-68/SmartTube-Shorts-Slider/main/tools/start.sh) && sh -c "$s" sh "$@"' sh
```

**Windows — PowerShell**

```powershell
& ([scriptblock]::Create((Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/valoche-68/SmartTube-Shorts-Slider/main/tools/start.ps1').Content))
```

[Installation walkthrough →](docs/install.md) · [Read the full script →](tools/install_slider.py)

*The first Short can still take time to load. Preparation only applies to the next Short.*

---

Based on [SmartTube](https://github.com/yuliskov/SmartTube) · [Build & maintenance](docs/development.md) · [MIT](LICENSE)
