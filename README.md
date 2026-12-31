# scan_book_phone

Transforme les photos d'un livre prises à l'iPhone en un PDF cherchable et un fichier Markdown, avec une seule commande sur le Mac.

Le traitement des pages (découpe, redressement, correction de la courbure, noir et blanc, OCR) est fait par [Aglaïa](https://github.com/yb85/aglaia). Le script ajoute ce qui manque pour des photos d'iPhone : conversion HEIC, remise à l'endroit, choix du DPI et configuration d'Aglaïa. Tout s'exécute sur le Mac : aucune photo n'est envoyée en ligne.

## Installation

Il faut un Mac et [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

Aglaïa est installé dans `.venv/`, et ses données restent dans `.aglaia/` : rien n'est ajouté au reste du système. Au premier livre, le script télécharge un petit modèle de détection des pages (environ 5 Mo).

## Utilisation

Garde l'iPhone en HEIC, envoie les photos sur le Mac (AirDrop, par exemple) dans un dossier, puis :

```bash
uv run scan-book ~/Downloads/mon-livre
```

Le résultat est dans `livres/mon-livre/` :

- `mon-livre.pdf` : les pages, avec le texte cherchable
- `mon-livre.md` : le texte seul
- `mon-livre.agl` : le projet Aglaïa, avec toutes les étapes

Les photos d'origine ne sont jamais modifiées.

### Options

| Option | Effet |
|---|---|
| `--color` | Garde la couleur, pour un livre illustré. Par défaut : noir et blanc. |
| `--name NOM` | Nom du livre. Par défaut : le nom du dossier. |
| `--profile PROFIL` | Type de prise de vue, voir ci-dessous. Par défaut : `book_curved_x2`. |
| `--format a4\|a5\|poche` | Calcule le DPI d'après le format d'une page, au lieu de l'estimer. |
| `--dpi N` | Impose le DPI. |
| `--lang CODES` | Langue du texte, par exemple `fr-FR+en-US`. Par défaut : `fr-FR`. |
| `--force` | Refait de zéro un livre qui existe déjà. Les corrections faites à la main dans Aglaïa sont perdues. |

### Profils

| Profil | Photos |
|---|---|
| `book_curved_x2` | Livre ouvert, deux pages par photo, pages courbées |
| `book_curved_joint` | Comme le précédent, avec une autre méthode de redressement |
| `book_flat_x2` | Livre ouvert, deux pages par photo, pages à plat |
| `book_curved_x1` | Une page par photo, courbée |
| `book_flat_x1` | Une page par photo, à plat |
| `sheet_flat_x1` | Feuilles volantes |

## Conseils de prise de vue

- Le livre doit remplir presque tout le cadre, avec une petite marge.
- Lumière régulière, sans ombre du téléphone ni reflet.
- Fond uni et sombre autour du livre.
- Photographie les pages dans l'ordre.

## Si le résultat est mauvais

**Vérifie d'abord le DPI**, affiché au début du traitement. Toutes les corrections en dépendent. Par défaut, il est estimé d'après la taille des lettres, à 20 % près. Lettres cassées, taches ou pages déformées : relance avec `--force` et `--format` ou `--dpi`.

**Sens des photos** : une photo couchée ou à l'envers est remise à l'endroit d'après son texte. Une photo avec trop peu de texte est laissée telle quelle, et son nom est affiché.

## Limites

- Les pages suivent l'ordre alphabétique des noms de fichiers. Renomme les photos si la série passe de `IMG_9999` à `IMG_0001`, ou si les numéros n'ont pas la même longueur (`10.jpg` passe avant `2.jpg`).
- **Illustrations** : Aglaïa repère les pages par leur texte. Une illustration pleine page ou une page blanche est donc absente du livre, même avec `--color`. Le script affiche les photos concernées à la fin. Une illustration qui dépasse de la zone de texte peut aussi être rognée.
- Les réglages ont été vérifiés sur des pages générées par ordinateur, pas encore sur de vraies photos.

## Développement

```bash
uv run pytest
uv run ruff check --fix && uv run ruff format
cp docs/git_hooks/* .git/hooks/     # nécessite Node.js
```

Règles du projet : [`AGENTS.md`](AGENTS.md).

Aglaïa est distribué sous licence PolyForm Shield 1.0.0.
