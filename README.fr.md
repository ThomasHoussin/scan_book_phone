# Scan Book Phone

[English](README.md) | **Français**

Photographier un livre à l'iPhone, lancer une commande sur le Mac, obtenir un PDF propre.

Le traitement des pages est fait par [Aglaïa](https://github.com/yb85/aglaia). Ce projet ajoute ce qui manque pour
partir de photos d'iPhone : conversion HEIC, remise à l'endroit, choix du DPI et configuration automatique.

Tout s'exécute sur le Mac : aucune photo n'est envoyée en ligne.

> **État du projet** : essayé sur 9 photos d'un vrai livre, une page par photo. Les doubles pages n'ont été essayées que
> sur des images générées par ordinateur.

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

Dans l'ordre, et de la même façon pour tout le livre. Le format HEIC par défaut de l'iPhone convient.

- **Petit livre** : livre ouvert, deux pages par photo, téléphone en largeur.
- **Grand livre** (A4 par exemple) : une page par photo, téléphone en hauteur.

Pour une bonne photo :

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
| `mon-livre.pdf` | Les pages redressées, en images |
| `mon-livre.agl` | Le projet Aglaïa, avec toutes les étapes du traitement |

Les photos d'origine ne sont jamais modifiées.

## Options

| Option | Effet |
|---|---|
| `--color` | Garder la couleur (noir et blanc par défaut) |
| `--name "Mon livre"` | Nom du livre (nom du dossier par défaut) |
| `--profile book_flat_x2` | Type de photos, voir ci-dessous |
| `--format a5` | Format d'une page : `a4`, `a5` ou `poche` |
| `--dpi 300` | Résolution réelle des photos, si elle est connue |
| `--force` | Refaire de zéro un livre existant ; les corrections faites à la main dans Aglaïa sont perdues |

Sans `--profile`, le profil est choisi d'après la forme des photos. Il est affiché au début.

| Photos | Pages courbées | Pages à plat |
|---|---|---|
| Deux pages par photo | `book_curved_x2` (par défaut si les photos sont en largeur) | `book_flat_x2` |
| Une page par photo | `book_curved_x1` (peut couper du texte, voir Limites) | `book_flat_x1` (par défaut si les photos sont en hauteur) |
| Feuilles volantes | | `sheet_flat_x1` |

`book_curved_joint` est une autre méthode de redressement pour les doubles pages, à essayer si les lignes restent courbes.

## Ce que fait la commande

1. Convertit les HEIC en JPEG, dans un dossier temporaire.
2. Remet à l'endroit les photos couchées ou à l'envers, d'après le sens du texte.
3. S'il y a une page par photo, recadre la photo sur les bords du papier.
4. Estime le DPI d'après la taille des lettres. L'iPhone inscrit toujours 72 dpi, ce qui fausserait le traitement.
5. Lance Aglaïa : séparation des doubles pages, redressement, correction de la courbure (profils « pages courbées » seulement), noir et blanc.
   Les pages avec une zone sombre restent en couleur.
6. Signale les photos dont une page manque dans le livre.

## Limites

- **Pas de texte** : le PDF ne contient que des images. Pour y chercher des mots, il faut le passer dans un outil d'OCR.
- **Doubles pages** : Aglaïa repère les pages par leur texte. Les illustrations pleine page et les pages blanches sont
  absentes du livre, et les frises et numéros de page peuvent être coupés. Les photos dont une page manque sont affichées
  à la fin. Avec une page par photo, toute la page est gardée.
- **Bords de page introuvables** (page qui remplit toute la photo, fond de la même couleur) : la photo est gardée entière,
  et son nom est affiché. Si elle était penchée de plus de 5°, ou si elle reste en couleur, la page peut rester de travers. Laisser voir la table tout
  autour de la page : sans elle, un cadre imprimé peut être pris pour le bord du papier, et le reste est coupé.
- **Pages sombres en noir et blanc** : avec une page par photo, une page sombre ou qui contient un bloc sombre
  (texte blanc sur fond noir, dessin) est gardée en photo couleur, et son nom est affiché. Ces pages alourdissent le PDF.
  Avec deux pages par photo, leur texte peut être perdu : utiliser `--color`.
- **Page blanche en noir et blanc** : elle peut se remplir de petits points.
- **Pages courbées, une page par photo** : les lignes restent un peu courbes près de la reliure. `--profile book_curved_x1`
  les aplatit, mais peut couper les premières lettres des lignes : sur un vrai livre de 161 pages, une vingtaine étaient
  touchées.
- **Doigts** : ceux qui tiennent la page restent visibles.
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
