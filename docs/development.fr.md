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

Chaque tag stable inclut le correctif média et les références publiques des sous-modules. Sur `main`, `fork/apply_media_patch.py` vérifie le commit de `MediaServiceCore` indiqué dans `fork/config.json`. Sur un tag publié, il vérifie le canal stable, le commit média et l’empreinte des fichiers à partir de `fork/build.json`. Le script peut être relancé sans appliquer deux fois le correctif.

La base de développement est SmartTube `33.07s`. La préparation du prochain Short réutilise le dernier client de lecture qui a fonctionné, dans un contexte séparé. Les tentatives de dépannage de la vidéo en cours restent propres à cette vidéo. Pour reconstruire un tag jusqu’à `v32.99-stable-slider` dont le script refuse son propre sous-module, vérifiez `fork/build.json` et appliquez le correctif média fourni par ce tag.

## Développer

Installer JDK 17 (requis par Gradle 7.5 ; les JDK plus récents comme JDK 21 ne sont pas pris en charge), Android SDK 34, build-tools 30.0.3 et NDK 21.0.6113669 (facultatif pour un build debug local qui émet seulement un avertissement de strip des bibliothèques natives, requis pour un build release). Configurer `local.properties` ou `ANDROID_HOME`. Ne jamais versionner `keystore.properties`, une clé ou un mot de passe. Le hook local peut être activé avec :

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

Les tests du lecteur, du module vidéo et de SABR utilisent tous Robolectric 4.11.1 sous JDK 17. La commande exécute toutes les suites du lecteur et de SABR. Dans le module vidéo, elle sélectionne des tests sur données locales pour éviter toute dépendance à un compte ou à une vidéo en ligne.

Après une modification de l'application ou du sous-module, exécuter `python3 fork/update_patches.py`, puis relire `fork/shorts.patch` et `fork/mediaservice.patch` ; **incrémenter explicitement la révision de publication** dans `fork/config.json` pour publier un correctif (hotfix) sur une version officielle déjà publiée (garder la même révision si le changement vise uniquement la prochaine version officielle). La génération utilise une liste explicite de fichiers publics pour le patch de l'application. Ne pas ajouter une modification générique au moteur vidéo sans validation spécifique.

Les comportements couverts incluent : migration des préférences, préférences natives cohérentes, masquage indépendant, demandes anticipées dédupliquées et annulables, cache consommable une fois, expiration et contexte d'historique isolé. Les tests de navigation vérifient aussi la conservation de l'identité des Shorts, les listes mixtes sans playlist de section, les fins de liste et l'annulation des réponses tardives. La préparation réutilise le fournisseur de formats dans une instance distincte ; si elle échoue, la lecture normale garde ses propres replis.

## Reproduire une release depuis le dépôt principal

```sh
python3 .github/scripts/release.py prepare --channel stable --tag 33.07s --folder /chemin/neuf/build-stable
python3 .github/scripts/release.py build --channel stable --folder /chemin/neuf/build-stable
```

Les scripts en ligne de commande (`release.py`, `install_slider.py`, `configure_shorts.py`) acceptent `--channel stable` par compatibilité et refusent toute autre valeur de canal. La préparation exige la configuration locale de signature ignorée par Git, ou les variables `SIGNING_KEY` (base64), `KEY_STORE_PASSWORD`, `ALIAS`, `KEY_PASSWORD`. La clé doit correspondre à l'empreinte publique configurée. Les APK sont contrôlés après construction : package, version interne, signature, bibliothèques natives et adresses de mise à jour compilées.

Le code de version Android suit la formule `N * 100 + R`, avec `1 ≤ R < 100` et `2449 < versionCode < 2_100_000_000`. Pour SmartTube `33.07` (code `2497`), la révision `7` donne `249707`. Le titre public est « SmartTube Shorts Slider 33.07 — stable » et le tag est `v33.07-stable-slider`. Les fichiers publiés sont immuables. Pour un correctif sur la même base, augmentez `revision` dans `fork/config.json`. La nouvelle publication conserve le titre et utilise un tag distinct tel que `v33.07-stable-slider.8`.

## Automatisation GitHub

GitHub Actions utilise uniquement Linux et Windows. Les tests Unix simulent les commandes de macOS et de Homebrew avec des fichiers locaux. Ils ne valident pas l’installation sur un vrai Mac.

Les workflows GitHub Actions restent sur `main`. Les tags contiennent les sources compilées, les correctifs et les scripts de construction. Cette séparation permet de publier un tag même si la CI change pendant une compilation.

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
