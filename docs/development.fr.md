# Construction et maintenance

[Accueil](../README.fr.md) · [English](development.md) · **Français**

## Organisation

`main` contient le développement du fork, la documentation, l’installateur ADB, l’outil expérimental de réglages officiels et l’automatisation. Shorts Slider publie uniquement le canal stable ; les APK publiés sont construits dans un checkout séparé du tag officiel stable exact et ne qualifient jamais arbitrairement du code de `master`.

- `fork/config.json` : origine, base de comparaison, révision du fork et empreinte publique attendue du certificat.
- `fork/shorts.patch` : modifications de l'application et tests.
- `fork/mediaservice.patch` : préparation isolée du Short suivant pour le sous-module officiel stable `MediaServiceCore` épinglé.
- `fork/build.json` dans chaque tag publié : provenance du build. `build-info.json` dans la release ajoute le commit de source final et les empreintes des APK.

Le sous-module média du tag reste épinglé au commit officiel. Son patch public doit être appliqué avant compilation :

```sh
git submodule update --init --recursive
python3 fork/apply_media_patch.py
```

Le patch média est inclus dans chaque tag stable publié ; il n’y a aucune dépendance à un commit privé de sous-module. Sur `main` (sans `fork/build.json`), le script local vérifie `MediaServiceCore` par rapport à `media_base_commit` dans `fork/config.json`, refuse un commit inconnu et applique `fork/mediaservice.patch` de manière idempotente. Sur le checkout d’un tag stable publié, il lit `fork/build.json` (`channel`, `media_commit` et `patch_sha256`), vérifie que l’empreinte des fichiers `fork/` et le sous-module `MediaServiceCore` épinglé correspondent aux métadonnées du build (y compris sur d’anciens tags stables qui conservent leurs métadonnées d’origine), puis applique `fork/mediaservice.patch` de manière idempotente — y compris lorsque le commit média officiel du tag a avancé au-delà de la base de développement de `main` dans `fork/config.json` (par exemple `v32.99-stable-slider` tant que `main` reste sur la base `32.97`). Un sous-module non initialisé, des métadonnées non stables, un commit épinglé divergent ou des métadonnées incompatibles sont refusés avant toute modification de fichier.

Les tags stables immuables déjà publiés avant cette mise à jour du script (comme les anciens tags stables jusqu’à `v32.99-stable-slider` lorsque leur commit média diffère de `fork/config.json`) embarquent encore l’ancienne version du script ; pour recompiler localement l’un de ces anciens tags stables, appliquer directement son `fork/mediaservice.patch` dans `MediaServiceCore` après vérification de `fork/build.json`, ou utiliser le script `fork/apply_media_patch.py` mis à jour depuis `main`. Sur `main`, `fork/mediaservice.patch` conserve la préparation isolée du suivant et l’API officielle de sélection des clients sur la base de développement actuelle (`32.97`).

## Développer

Installer JDK 17 (requis par Gradle 7.5 ; les JDK plus récents comme JDK 21 ne sont pas pris en charge), Android SDK 34, build-tools 30.0.3 et NDK 21.0.6113669 (facultatif pour un build debug local qui émet seulement un avertissement de strip des bibliothèques natives, requis pour un build release). Configurer `local.properties` ou `ANDROID_HOME`. Ne jamais versionner `keystore.properties`, une clé ou un mot de passe. Le hook local peut être activé avec :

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

Robolectric est fixé à 4.11.1 dans le module commun pour ces tests sous JDK 17 ; l'ancienne version 4.6.1 ne sait pas instrumenter les classes Java 17.

Après une modification de l'application ou du sous-module, exécuter `python3 fork/update_patches.py`, puis relire `fork/shorts.patch` et `fork/mediaservice.patch` ; **incrémenter explicitement la révision de publication** dans `fork/config.json` pour publier un correctif (hotfix) sur une version officielle déjà publiée (garder la même révision si le changement vise uniquement la prochaine version officielle). La génération utilise une liste explicite de fichiers publics pour le patch de l'application. Ne pas ajouter une modification générique au moteur vidéo sans validation spécifique.

Les comportements couverts incluent : migration des préférences, préférences natives cohérentes, masquage indépendant, demandes anticipées dédupliquées et annulables, cache consommable une fois, expiration et contexte d'historique isolé. Les tests de navigation vérifient aussi la conservation de l'identité des Shorts, les listes mixtes sans playlist de section, les fins de liste et l'annulation des réponses tardives. La préparation réutilise le fournisseur de formats dans une instance distincte ; si elle échoue, la lecture normale garde ses propres replis.

## Reproduire une release depuis le dépôt principal

```sh
python3 .github/scripts/release.py prepare --channel stable --tag 32.99s --folder /chemin/neuf/build-stable
python3 .github/scripts/release.py build --channel stable --folder /chemin/neuf/build-stable
```

Les scripts en ligne de commande (`release.py`, `install_slider.py`, `configure_shorts.py`) acceptent `--channel stable` par compatibilité et refusent toute autre valeur de canal. La préparation exige la configuration locale de signature ignorée par Git, ou les variables `SIGNING_KEY` (base64), `KEY_STORE_PASSWORD`, `ALIAS`, `KEY_PASSWORD`. La clé doit correspondre à l'empreinte publique configurée. Les APK sont contrôlés après construction : package, version interne, signature, bibliothèques natives et adresses de mise à jour compilées.

Une version officielle de code `N` et une révision `R` du fork produisent `N * 100 + R`, avec `1 ≤ R < 100` et `2449 < versionCode < 2_100_000_000`. Par exemple, la version officielle `32.99` (`2489`) et la révision `7` donnent `248907`, même si la base de comparaison sur `main` dans `fork/config.json` reste sur une version antérieure (`32.97` / `2487`) tant que les patchs relus s'appliquent proprement et passent la validation. Le tag public standard est `v32.99-stable-slider`. La révision reste dans les métadonnées internes de l’APK pour les mises à jour ; elle n’apparaît pas dans le tag standard, les noms de téléchargement ni la présentation de la release. Le titre visible reste « SmartTube Shorts Slider 32.99 — stable ». Ne jamais remplacer les binaires d'un tag déjà publié. Pour publier un correctif (hotfix) sur une version officielle déjà publiée, incrémenter explicitement `revision` dans `fork/config.json` : `release.py` garde le titre visible inchangé et publie sous le tag technique `v<version>-stable-slider.<R>` (par exemple `v32.99-stable-slider.8`) dès lors que le tag de base est déjà publié. Pour cibler uniquement la prochaine version officielle, `revision` peut rester inchangée.

## Automatisation GitHub

GitHub Actions utilise uniquement Linux et Windows. Les tests Unix simulent les commandes de macOS et de Homebrew avec des fichiers locaux. Ils ne valident pas l’installation sur un vrai Mac.

Le workflow `release-shorts-slider.yml` s’exécute toutes les six heures ou manuellement (avec le seul paramètre `retry`, sans paramètre `channel`). Il consulte les releases officielles stables, ignore annonces, brouillons, préversions et alias, choisit le tag officiel stable exact, initialise les sous-modules, applique les patchs, lance les tests et construit les APK stables. `CI.yml` valide les tests Python, l’aide des lanceurs, les fichiers sensibles et l’application Android stable, avec un mode manuel facultatif `build_install_apk` pour construire des APK stables signés sans publication. Les secrets de signature n’apparaissent ni dans les commandes interpolées ni dans les fichiers publiés.

La publication passe par un brouillon dont les fichiers sont téléchargés et comparés avant exposition. Le tag référence le commit de source compilé. Les métadonnées OTA ne changent qu'après publication vérifiée. Le manifeste stable (`smarttube_stable.json`) est aussi disponible sous l'alias `smarttube_stable2.json`.

Le fichier `.github/release-state.json`, conservé sur `main`, mémorise les résultats stables par canal, commit officiel et empreinte des modifications. Aucune branche d’automatisation séparée n’est nécessaire. Un échec identique est ignoré lors des passages suivants. Pour réessayer : lancement manuel avec `retry=true`. Lorsque l’empreinte des patchs change sans incrémenter `revision` alors que la même base officielle et la même révision sont déjà prouvées publiées via l’état, les exécutions planifiées et les lancements manuels par défaut (`retry=false`) ignorent la publication (en attendant la prochaine version officielle), tandis qu’un lancement manuel avec `retry=true` reste strict et refuse plutôt que de remplacer un tag publié ou de publier une révision ambiguë. Une réponse d'upload perdue est réconciliée en vérifiant les fichiers présents par leurs noms et leurs octets, puis les fichiers manquants sont envoyés. L'ensemble complet reste obligatoire avant publication.

Après interruption, conserver le brouillon et son tag. Les fichiers déjà présents sont lus avec `gh release view`, qui donne accès aux brouillons. La relance peut reprendre le dossier `release-build/stable` après contrôle des sources, signatures et architectures. Si le runner a disparu, elle reconstruit depuis le commit exact du tag existant après vérification de sa provenance et de ses sous-modules ; le tag et le code de l'application restent identiques. Une construction locale incomplète est conservée pour inspection. Les fichiers déjà envoyés doivent correspondre aux octets reconstruits ; tout écart bloque la reprise. Aucun brouillon ni tag n'est supprimé automatiquement. Un APK publié n'est pas remplacé. Les fichiers de publication validés sont aussi conservés pendant 30 jours comme artefacts GitHub Actions, y compris après un échec, sans les éléments de signature privés. Un défaut de publication des métadonnées peut être réparé par une relance qui vérifie les sources de la release existante. Une écriture d'état à réponse incertaine est vérifiée par relecture, avec trois tentatives au maximum ; un état concurrent différent est préservé. Chaque publication récupère les derniers commits de `main` par avance rapide avant d’écrire les métadonnées OTA, afin de conserver tout état déjà enregistré entre-temps. Un changement portant uniquement sur ce fichier d’état ne relance pas la validation Android.

Les rapports de tests sont conservés 30 jours dans les artefacts Actions. Aucun workflow ne supprime immédiatement tous les journaux. VirusTotal est indépendant de la preuve de construction : si une clé est configurée, l’action analyse les publications stables, soumet les APK, puis ajoute uniquement des liens vers les rapports réels.

## Script officiel expérimental

Le script n’est pas une alternative validée à l’APK Shorts Slider. Les essais rapportés avec l’officiel n’ont pas reproduit le comportement attendu. Les tests synthétiques valident uniquement les préférences et les sauvegardes ; voir [le statut de cette piste](official-settings.fr.md).

La compatibilité est explicitement limitée aux versions officielles `32.56` (`2446`) et `32.68` (`2458`) ; les versions officielles plus récentes sont refusées tant qu'elles n'ont pas été vérifiées. Avant d'accepter une nouvelle version officielle, comparer ses préférences `PlayerTweaksData`, `PlayerData`, `GeneralData`, `AppPrefs` et `SharedPreferencesBase` à celles déjà prises en charge. Valider l'encodage, les indices, les valeurs par défaut et la restauration, puis ajouter la version au tableau de compatibilité du script et à sa documentation. L'automatisation des APK ne doit pas élargir silencieusement la compatibilité du script.

## Validation sur appareil

Les tests logiciels et l’inspection des APK ne remplacent pas les essais Fire TV. Vérifier sur l’appareil une mise à jour sans désinstallation, les préférences conservées, le bouton masqué/affiché, les vidéos longues verticales, les fins de listes, ainsi que le parcours sauvegarde/modification/restauration du script. La validation complète sur appareil reste à terminer.

Comparer les transitions avec et sans préparation sur le même appareil et le même réseau ; rapporter le protocole et les mesures avant toute affirmation chiffrée. Ne pas publier de logs contenant des adresses de flux signées, des comptes ou des jetons.

Le [diagnostic des transitions Shorts](shorts-performance-diagnostic.fr.md) documente les limites des journaux existants et les corrections locales du cycle de préparation.
