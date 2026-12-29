# SmartTube Shorts Slider

Notre version de SmartTube pour naviguer entre les Shorts et piloter leur lecture automatique sur TV.

[English](README.md) · **Français**

## ▶️ Ce que change notre APK

- **Bouton de lecture automatique** avant « Qualité ». Activez-le pour passer au prochain Short disponible ou désactivez-le pour lire le Short en boucle. Le bouton peut être masqué.
- **Navigation entre Shorts** depuis l’accueil et les autres sections. Utilisez ↑ et ↓ ou modifiez les raccourcis dans les réglages.
- **Préparation facultative du suivant** dans un cache séparé. Seules les informations de lecture d’un Short sont récupérées à l’avance.

**Ces trois fonctions sont activées sur les nouveaux profils.** Les mises à jour conservent vos choix.

**[Télécharger notre APK stable](https://github.com/valoche-68/SmartTube-Shorts-Slider/releases/latest)**

[Utilisation et réglages de Shorts Slider →](docs/manual-setup.fr.md) · [Installation et mises à jour →](docs/user-guide.fr.md#télécharger-et-mettre-à-jour)

## 📲 Installer notre APK par ADB

Collez la commande adaptée à votre PC. L’assistant vérifie Python et ADB, installe les outils manquants sur les systèmes compatibles, puis vous guide pour installer la **version stable** sur la TV. Une autorisation système peut être demandée. L’application reste fermée.

**Linux / macOS — Terminal**

```sh
sh -c 's=$(curl -fsSL https://raw.githubusercontent.com/valoche-68/SmartTube-Shorts-Slider/main/tools/start.sh) && sh -c "$s" sh "$@"' sh
```

**Windows — PowerShell**

```powershell
& ([scriptblock]::Create((Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/valoche-68/SmartTube-Shorts-Slider/main/tools/start.ps1').Content))
```

[Mode d’emploi de l’installation →](docs/install.fr.md) · [Voir le script complet →](tools/install_slider.py)

*Le chargement du premier Short peut prendre du temps. La préparation ne concerne que le Short suivant.*

---

Basé sur [SmartTube](https://github.com/yuliskov/SmartTube) · [Construction et maintenance](docs/development.fr.md) · [MIT](LICENSE)
