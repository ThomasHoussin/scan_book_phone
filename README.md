# Scan Book Phone

**English** | [Français](README.fr.md)

Photograph a book with an iPhone, run one command on a Mac, get a searchable PDF and the text in Markdown.

The page processing is done by [Aglaïa](https://github.com/yb85/aglaia). This project adds what is missing to start from
iPhone photos: HEIC conversion, turning photos upright, choosing the DPI, and automatic setup.

Everything runs on the Mac: no photo is sent online.

> **Project status**: the whole chain works on computer-generated pages. It has not been tried on photos of a real book
> yet.

The command prints its messages in French.

## Requirements

- A Mac (tested: Apple Silicon, macOS 27)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)

## Getting started

**1. Get the project**

```bash
git clone https://github.com/ThomasHoussin/scan_book_phone.git
cd scan_book_phone
```

**2. Photograph the book**

Open book, two pages per photo, in order. The iPhone's default HEIC format is fine.

- The book almost fills the frame, with a small margin.
- The light is even, with no phone shadow or glare.
- The background around the book is plain and dark.

**3. Send the photos to the Mac**, with AirDrop for example, and put them in a folder named after the book.

**4. Run the command**

```bash
uv run scan-book ~/Downloads/my-book --lang en-US
```

The first run takes longer: it installs the dependencies (about 400 MB) and downloads the page detection model (about
5 MB). Everything stays in the project folder.

**5. Open the result**, in `livres/my-book/`:

| File | Content |
|---|---|
| `my-book.pdf` | The straightened pages, with searchable text |
| `my-book.md` | The text alone |
| `my-book.agl` | The Aglaïa project, with every processing step |

The original photos are never modified.

## Options

| Option | Effect |
|---|---|
| `--color` | Keep colour (black and white by default) |
| `--name "My book"` | Book name (folder name by default) |
| `--lang fr-FR+en-US` | Language(s) of the text (`fr-FR` by default) |
| `--profile book_flat_x2` | Type of photos, see below |
| `--format a5` | Size of one page: `a4`, `a5` or `poche` (French paperback, 110 × 178 mm) |
| `--dpi 300` | True resolution of the photos, if known |
| `--force` | Rebuild an existing book from scratch; corrections made by hand in Aglaïa are lost |

Choose the profile that matches the photos:

| Photos | Curved pages | Flat pages |
|---|---|---|
| Open book, two pages per photo | `book_curved_x2` (default) | `book_flat_x2` |
| One book page per photo | `book_curved_x1` | `book_flat_x1` |
| Loose sheets | | `sheet_flat_x1` |

`book_curved_joint` is another straightening method for the default case, worth trying if lines stay curved.

## What the command does

1. Converts HEIC photos to JPEG, in a temporary folder.
2. Turns sideways and upside-down photos upright, from the direction of the text.
3. Estimates the DPI from the size of the letters. iPhones always write 72 dpi, which would throw the processing off.
4. Runs Aglaïa: splitting the two pages, straightening, curve correction, black and white, OCR.
5. Lists the photos with a page missing from the book.

## Limits

- **Full-page illustrations and blank pages**: Aglaïa finds pages by their text, so these are missing from the book, even
  with `--color`. The command lists the photos concerned at the end. An illustration that extends beyond the text area
  can also be cropped.
- **Page order**: this is the alphabetical order of the files. Rename the photos if the series goes from `IMG_9999` to
  `IMG_0001`, or if the numbers have different lengths (`10.jpg` comes before `2.jpg`).
- **Photos with very little text**: their orientation cannot be checked. They are left as they are, and their names are
  displayed.

## Troubleshooting

**Broken letters, smudges or distorted pages**: this is usually the DPI. It is displayed at the start, and the estimate is
accurate to about 20%. Run again with the size of the book:

```bash
uv run scan-book ~/Downloads/my-book --lang en-US --format a5 --force
```

**"Ce livre existe déjà"** (this book already exists): add `--force` to rebuild it, or `--name` to create another one.

## Development

```bash
uv run pytest
uv run ruff check --fix && uv run ruff format
cp docs/git_hooks/* .git/hooks/     # commit message checks, requires Node.js
```

The project rules are in [AGENTS.md](AGENTS.md).

Aglaïa is a separate project, installed as a dependency and distributed under the
[PolyForm Shield 1.0.0](https://polyformproject.org/licenses/shield/1.0.0/) license.
