# Scan Book Phone

[English](README.md) | **Français**

Photographier un livre à l'iPhone, lancer une commande sur le Mac, obtenir un PDF cherchable et le texte en Markdown.

Le traitement des pages est fait par [Aglaïa](https://github.com/yb85/aglaia). Ce projet ajoute ce qui manque pour
partir de photos d'iPhone : conversion HEIC, remise à l'endroit, choix du DPI et configuration automatique.

Tout s'exécute sur le Mac : aucune photo n'est envoyée en ligne.

> **État du projet** : la chaîne complète fonctionne sur des pages générées par ordinateur. Elle n'a pas encore été
> essayée sur les photos d'un vrai livre.

## Prérequis

- Un Mac (testé : Apple Silicon, macOS 27)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

## Démarrage

**1. Récupérer le projet**

```bash
git clone https://github.com/ThomasHoussin/scan_book_phone.git
cd scan_book_phone
```

**2. Photographier le livre**

Livre ouvert, deux pages par photo, dans l'ordre. Le format HEIC par défaut de l'iPhone convient.

- Le livre remplit presque tout le cadre, avec une petite marge.
- La lumière est régulière, sans ombre du téléphone ni reflet.
- Le fond autour du livre est uni et sombre.

**3. Envoyer les photos sur le Mac**, par AirDrop par exemple, et les mettre dans un dossier qui porte le nom du livre.

**4. Lancer la commande**

```bash
uv run scan-book ~/Downloads/mon-livre
```

Le premier lancement est plus long : il installe les dépendances (environ 400 Mo) et télécharge le modèle de détection
des pages (environ 5 Mo). Tout reste dans le dossier du projet.

**5. Ouvrir le résultat**, dans `livres/mon-livre/` :

| Fichier | Contenu |
|---|---|
| `mon-livre.pdf` | Les pages redressées, avec le texte cherchable |
| `mon-livre.md` | Le texte seul |
| `mon-livre.agl` | Le projet Aglaïa, avec toutes les étapes du traitement |

Les photos d'origine ne sont jamais modifiées.

## Options

| Option | Effet |
|---|---|
| `--color` | Garder la couleur (noir et blanc par défaut) |
| `--name "Mon livre"` | Nom du livre (nom du dossier par défaut) |
| `--lang fr-FR+en-US` | Langue(s) du texte (`fr-FR` par défaut) |
| `--profile book_flat_x2` | Type de photos, voir ci-dessous |
| `--format a5` | Format d'une page : `a4`, `a5` ou `poche` |
| `--dpi 300` | Résolution réelle des photos, si elle est connue |
| `--force` | Refaire de zéro un livre existant ; les corrections faites à la main dans Aglaïa sont perdues |

Choisir le profil selon les photos :

| Photos | Pages courbées | Pages à plat |
|---|---|---|
| Livre ouvert, deux pages par photo | `book_curved_x2` (par défaut) | `book_flat_x2` |
| Une page de livre par photo | `book_curved_x1` | `book_flat_x1` |
| Feuilles volantes | | `sheet_flat_x1` |

`book_curved_joint` est une autre méthode de redressement pour le cas par défaut, à essayer si les lignes restent courbes.

## Ce que fait la commande

1. Convertit les HEIC en JPEG, dans un dossier temporaire.
2. Remet à l'endroit les photos couchées ou à l'envers, d'après le sens du texte.
3. Estime le DPI d'après la taille des lettres. L'iPhone inscrit toujours 72 dpi, ce qui fausserait le traitement.
4. Lance Aglaïa : séparation des deux pages, redressement, correction de la courbure, noir et blanc, OCR.
5. Signale les photos dont une page manque dans le livre.

## Limites

- **Illustrations pleine page et pages blanches** : Aglaïa repère les pages par leur texte, donc celles-ci sont absentes
  du livre, même avec `--color`. La commande affiche les photos concernées à la fin. Une illustration qui dépasse de la
  zone de texte peut aussi être rognée.
- **Ordre des pages** : c'est l'ordre alphabétique des fichiers. Renommer les photos si la série passe de `IMG_9999` à
  `IMG_0001`, ou si les numéros n'ont pas la même longueur (`10.jpg` passe avant `2.jpg`).
- **Photos avec très peu de texte** : leur sens ne peut pas être vérifié. Elles sont laissées telles quelles, et leur nom
  est affiché.

## Dépannage

**Lettres cassées, taches ou pages déformées** : c'est le plus souvent le DPI. Il est affiché au début, et l'estimation
est juste à environ 20 % près. Relancer en indiquant le format du livre :

```bash
uv run scan-book ~/Downloads/mon-livre --format a5 --force
```

**« Ce livre existe déjà »** : ajouter `--force` pour le refaire, ou `--name` pour en créer un autre.

## Développement

```bash
uv run pytest
uv run ruff check --fix && uv run ruff format
cp docs/git_hooks/* .git/hooks/     # vérification des messages de commit, nécessite Node.js
```

Les règles du projet sont dans [AGENTS.md](AGENTS.md).

Aglaïa est un projet distinct, installé comme dépendance et distribué sous licence
[PolyForm Shield 1.0.0](https://polyformproject.org/licenses/shield/1.0.0/).
