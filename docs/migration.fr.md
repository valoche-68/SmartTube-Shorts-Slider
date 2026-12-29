# Mettre à jour ou migrer vers la stable

[Accueil](../README.fr.md) · [English](migration.md) · **Français**

## Mettre à jour SmartTube Shorts Slider

Télécharger le nouvel APK stable (`org.smarttube.stable`). Vérifier `SHA256SUMS` et l’empreinte du certificat publiée dans le [guide complet](user-guide.fr.md#certificat-de-signature). Conserver une sauvegarde récente hors de la TV.

Une mise à jour de même identifiant et même signature s’installe sans désinstallation :

```sh
adb install -r /chemin/vers/APK.apk
```

Si Android signale une signature incompatible ou un numéro de version trop bas, arrêter et identifier la version installée. Ne pas ajouter automatiquement une désinstallation ou un contournement de rétrogradation.

## Passer d’un autre identifiant de paquet à la stable

Shorts Slider publie uniquement le paquet stable (`org.smarttube.stable`). Passer d’une installation utilisant un autre identifiant de paquet Android installe une application distincte : **Android ne transfère pas automatiquement les réglages, l’historique ni les comptes d’un paquet à un autre**.

Pour reprendre vos réglages, créer une sauvegarde complète dans l’application précédente, copier le ZIP sur un PC et vérifier qu’il est lisible, installer Shorts Slider stable (`org.smarttube.stable`), puis restaurer la sauvegarde via l’interface officielle. Vérifier ensuite les réglages et les comptes : certaines sessions peuvent demander une nouvelle connexion, et aucune restauration de compte n’est garantie.

## Application officielle ou version de debug

Une signature différente empêche l’installation directe. Le fork utilise l’identifiant officiel stable (`org.smarttube.stable`) : il ne peut pas cohabiter avec SmartTube officiel stable ni avec une version de debug portant le même identifiant.

1. Identifier l’identifiant de paquet et la signature actuellement installés. L’installateur de Shorts Slider refuse les variantes incompatibles ; les réglages officiels ne constituent pas une migration vers notre APK.
2. Si vous choisissez le fork, créer une sauvegarde complète récente dans l’application actuellement installée.
3. Copier le ZIP sur le PC, hors du stockage lié à l’application, vérifier sa lisibilité et conserver une copie. Ne pas supposer qu’une sauvegarde sur la TV survivra au remplacement de l’application.
4. Télécharger l’APK stable cible, puis vérifier son architecture, son SHA-256 et sa signature au préalable.
5. Une fois seulement ces vérifications terminées, remplacer l’installation `org.smarttube.stable` de signature différente, installer le nouvel APK stable et restaurer la sauvegarde via l’interface officielle.
6. Vérifier les réglages et les comptes. Certaines sessions peuvent demander une nouvelle connexion ; aucune restauration de compte n’est garantie.

Le projet ne fournit ni guide de désinstallation ni commande qui désinstalle automatiquement votre application. Les sauvegardes contiennent potentiellement des identifiants de session : les garder privées.
