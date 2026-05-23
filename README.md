# Discord Dashboard

Dossier portable pour générer et consulter un **dashboard de statistiques** à partir de ton export de données Discord (RGPD). Tu peux copier ce dossier où tu veux sur ton PC.

## Prérequis

- [Python 3.10+](https://python.org)
- Aucune bibliothèque externe à installer

## Utilisation rapide

1. Place ton export Discord sous forme de **`package.zip`** à la racine de ce dossier.

   Le zip doit contenir les dossiers `Compte`, `Messages`, `Serveurs`, etc. (comme après décompression de l’export Discord). Un seul niveau de sous-dossier est détecté automatiquement.

2. Double-clique sur **`start.bat`**.

   Le script lit `package.zip` **directement** (sans décompression), génère le site dans `dashboard/` et l’ouvre dans ton navigateur.

3. À chaque nouvel export Discord, **remplace `package.zip`** et relance le `.bat`.

## Structure du dossier

```
discord-dashboard/
├── package.zip                  ← ton export (à fournir / mettre à jour)
├── start.bat  ← lancer ici
├── README.md
├── tools/                       ← scripts d’analyse (ne pas supprimer)
│   ├── build_dashboard.py
│   ├── analyze_discord.py
│   ├── package_reader.py
│   ├── dashboard_template.html
│   └── vendor/
│       └── chart.umd.min.js     ← graphiques (hors ligne)
└── dashboard/                   ← site généré
    ├── index.html
    ├── stats.json
    └── vendor/
        └── chart.umd.min.js
```

> Le dashboard fonctionne **hors ligne** : les graphiques sont inclus localement, pas besoin d’Internet pour les consulter.

## Alternative sans zip

Tu peux aussi décompresser l’export directement à la racine de ce dossier (dossiers `Compte`, `Messages`, etc.). Le script utilisera le dossier s’il ne trouve pas de `package.zip`.

## Ligne de commande

```powershell
python tools\build_dashboard.py
```

Chemin explicite vers un zip ou un dossier :

```powershell
python tools\build_dashboard.py --package "C:\chemin\vers\package.zip"
```

Limiter l’échantillon d’activité (fichiers volumineux dans `Activité/`) :

```powershell
python tools\build_dashboard.py --activity-lines 500000
```

## Contenu du dashboard

| Onglet | Contenu |
|--------|---------|
| **Vue d’ensemble** | KPIs, heatmap, DM vs serveur, types de salons |
| **Chronologie** | Messages par mois, heure, jour, croissance annuelle |
| **Salons** | Top 50, recherche, explorateur par salon |
| **Serveurs** | Top 50, courbes mensuelles par serveur |
| **Vocal** | Temps total, sessions, top salons vocaux, courbes |
| **Contenu** | Longueur des messages, mots fréquents, liens, Nitro |
| **Activité Discord** | Clients, villes, types d’événements (échantillon) |

Les temps vocaux sont calculés à partir des événements `voice_disconnect` dans `Activité/modeling/` (durées plafonnées à 24 h par session pour filtrer les valeurs aberrantes de l’export).

## Dépannage

**Seule la vue d’ensemble s’affiche, les autres onglets sont vides**

Regénère le dashboard avec la dernière version (`start.bat`). Les anciennes versions chargeaient Chart.js depuis Internet ; la version actuelle l’embarque localement dans `dashboard/vendor/`.

**Erreur « Place ton export Discord sous forme de package.zip »**

Vérifie que `package.zip` est bien à la racine de ce dossier et qu’il contient au minimum `Compte/` et `Messages/`.

**Analyse lente**

Normal si ton zip inclut le dossier `Activité` (plusieurs Go). Le temps vocal parcourt ces fichiers en streaming ; laisse le script se terminer.

## Export officiel Discord

Documentation Discord : [Demande de données utilisateur](https://support.discord.com/hc/articles/360004957991)
