# Construction et maintenance

[Accueil](../README.fr.md) · [English](development.md) · **Français**

## Organisation

`main` contient le développement du fork, la documentation, l’installateur ADB, l’outil expérimental de réglages officiels et l’automatisation. Les APK publiés sont construits dans un checkout séparé du tag officiel exact : le nom du canal n'est jamais utilisé pour qualifier arbitrairement du code de `master`.

- `fork/config.json` : origine, base de comparaison, révision du fork et empreinte publique attendue du certificat.
- `fork/shorts.patch` : modifications de l'application et tests.
- `fork/mediaservice.patch` et `fork/mediaservice-beta.patch` : même préparation isolée, adaptée aux sous-modules officiels épinglés de chaque canal.
- `fork/build.json` dans chaque tag publié : provenance du build. `build-info.json` dans la release ajoute le commit de source final et les empreintes des APK.

Le sous-module média du tag reste épinglé au commit officiel. Son patch public doit être appliqué avant compilation :

```sh
git submodule update --init --recursive
python3 fork/apply_media_patch.py
```

Les deux patchs sont inclus dans chaque tag publié ; il n'y a pas de dépendance à un commit privé de sous-module. Le script local choisit le patch d'après le commit média officiel et refuse un commit inconnu. La stable et la bêta 32.97 épinglent le même commit média ; les deux patchs conservent la préparation isolée du suivant et l’API officielle de sélection des clients.

## Développer

Installer JDK 17 et Android SDK 34, build-tools 30.0.3 et NDK 21.0.6113669. Configurer `local.properties` ou `ANDROID_HOME`. Ne jamais versionner `keystore.properties`, une clé ou un mot de passe. Le hook local peut être activé avec :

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

Après une modification de l'application ou du sous-module, **incrémenter la révision de publication**, exécuter `python3 fork/update_patches.py`, puis relire les patchs de l'application et des deux canaux média. La génération utilise une liste explicite de fichiers publics pour le patch de l'application. Ne pas ajouter une modification générique au moteur vidéo sans validation spécifique.

Les comportements couverts incluent : migration des préférences, préférences natives cohérentes, masquage indépendant, demandes anticipées dédupliquées et annulables, cache consommable une fois, expiration et contexte d'historique isolé. Les tests de navigation vérifient aussi la conservation de l'identité des Shorts, les listes mixtes sans playlist de section, les fins de liste et l'annulation des réponses tardives. La préparation réutilise le fournisseur de formats dans une instance distincte ; si elle échoue, la lecture normale garde ses propres replis.

## Reproduire une release depuis le dépôt principal

```sh
python3 .github/scripts/release.py prepare --channel stable --tag 32.97s --folder /chemin/neuf/build-stable
python3 .github/scripts/release.py build --channel stable --folder /chemin/neuf/build-stable
```

La préparation exige la configuration locale de signature ignorée par Git, ou les variables `SIGNING_KEY` (base64), `KEY_STORE_PASSWORD`, `ALIAS`, `KEY_PASSWORD`. La clé doit correspondre à l'empreinte publique configurée. Les APK sont contrôlés après construction : package, version interne, signature, bibliothèques natives et adresses de mise à jour compilées.

Une version officielle de code `N`, révision `R` du fork, produit `N * 100 + R`, avec `1 ≤ R < 100`. Exemple : 2487 et révision 7 donnent 248707. Les tags correspondants sont `v32.97-stable-slider` et `v32.97-beta-slider`. La révision reste dans les métadonnées internes de l’APK pour les mises à jour ; elle n’apparaît pas dans le tag, les noms de téléchargement ni la présentation de la release. Les titres visibles restent « SmartTube Shorts Slider 32.97 — stable » et « SmartTube Shorts Slider 32.97 — beta ». Ne jamais remplacer les binaires d'un tag déjà publié ; incrémenter la révision.

## Automatisation GitHub

Le workflow `release-shorts-slider.yml` s'exécute toutes les six heures ou manuellement. Il consulte les releases officielles, ignore annonces et alias, choisit chaque tag exact, initialise les sous-modules, applique les patchs, lance les tests et construit les APK. Les secrets de signature n'apparaissent ni dans les commandes interpolées ni dans les fichiers publiés.

La publication passe par un brouillon dont les fichiers sont téléchargés et comparés avant exposition. Le tag référence le commit de source compilé. Les métadonnées OTA ne changent qu'après publication vérifiée. Le manifeste stable est aussi disponible sous l'alias `smarttube_stable2.json`.

Le fichier `.github/release-state.json`, conservé sur `main`, mémorise les résultats par canal, commit officiel et empreinte des modifications. Aucune branche d’automatisation séparée n’est nécessaire. Un échec identique est ignoré lors des passages suivants. Pour réessayer : lancement manuel avec `retry=true`. Une réponse d'upload perdue est réconciliée en vérifiant les fichiers présents par leurs noms et leurs octets, puis les fichiers manquants sont envoyés. L'ensemble complet reste obligatoire avant publication.

Après interruption, conserver le brouillon et son tag. Les fichiers déjà présents sont lus avec `gh release view`, qui donne accès aux brouillons. La relance peut reprendre le dossier `release-build/<canal>` après contrôle des sources, signatures et architectures. Si le runner a disparu, elle reconstruit depuis le commit exact du tag existant après vérification de sa provenance et de ses sous-modules ; le tag et le code de l'application restent identiques. Une construction locale incomplète est conservée pour inspection. Les fichiers déjà envoyés doivent correspondre aux octets reconstruits ; tout écart bloque la reprise. Aucun brouillon ni tag n'est supprimé automatiquement. Un APK publié n'est pas remplacé. Les fichiers de publication validés sont aussi conservés pendant 30 jours comme artefacts GitHub Actions, y compris après un échec, sans les éléments de signature privés. Un défaut de publication des métadonnées peut être réparé par une relance qui vérifie les sources de la release existante. Une écriture d'état à réponse incertaine est vérifiée par relecture, avec trois tentatives au maximum ; un état concurrent différent est préservé. Chaque publication récupère les derniers commits de `main` par avance rapide avant d’écrire les métadonnées OTA, afin de conserver les états déjà enregistrés entre les deux canaux. Un changement portant uniquement sur ce fichier d’état ne relance pas la validation Android.

Les rapports de tests sont conservés 30 jours dans les artefacts Actions. Aucun workflow ne supprime immédiatement tous les journaux. VirusTotal est indépendant de la preuve de construction : l'action soumet les APK si une clé est configurée, puis ajoute uniquement des liens vers les rapports réels.

## Script officiel expérimental

Le script n’est pas une alternative validée à l’APK Shorts Slider. Les essais rapportés avec l’officiel n’ont pas reproduit le comportement attendu. Les tests synthétiques valident uniquement les préférences et les sauvegardes ; voir [le statut de cette piste](official-settings.fr.md).

Avant d'accepter une nouvelle version officielle, comparer ses préférences `PlayerTweaksData`, `PlayerData`, `GeneralData`, `AppPrefs` et `SharedPreferencesBase` à celles déjà prises en charge. Valider l'encodage, les indices, les valeurs par défaut et la restauration, puis ajouter la version au tableau de compatibilité du script et à sa documentation. L'automatisation des APK ne doit pas élargir silencieusement la compatibilité du script.

## Validation sur appareil

Les tests logiciels et l’inspection des APK ne remplacent pas les essais Fire TV. Vérifier sur l’appareil une mise à jour sans désinstallation, les préférences conservées, le bouton masqué/affiché, les vidéos longues verticales, les fins de listes, ainsi que le parcours sauvegarde/modification/restauration du script. La validation complète sur appareil reste à terminer.

Comparer les transitions avec et sans préparation sur le même appareil et le même réseau ; rapporter le protocole et les mesures avant toute affirmation chiffrée. Ne pas publier de logs contenant des adresses de flux signées, des comptes ou des jetons.

Le [diagnostic des transitions Shorts](shorts-performance-diagnostic.fr.md) documente les limites des journaux existants et les corrections locales du cycle de préparation.
