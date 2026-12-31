# Scan Book Phone

**English** | [Français](README.fr.md)

Photograph a book with an iPhone, run one command on a Mac, get a clean PDF.

The page processing is done by [Aglaïa](https://github.com/yb85/aglaia). This project adds what is missing to start from
iPhone photos: HEIC conversion, turning photos upright, choosing the DPI, and automatic setup.

Everything runs on the Mac: no photo is sent online.

> **Project status**: tried on 9 photos of a real book, one page per photo. Two-page photos have only been tried on
> computer-generated images.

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

In order, and the same way for the whole book. The iPhone's default HEIC format is fine.

- **Small book**: open book, two pages per photo, phone held sideways (landscape).
- **Large book** (A4 for example): one page per photo, phone held upright (portrait).

For a good photo:

- The book almost fills the frame, with a small margin.
- The light is even, with no phone shadow or glare.
- The background around the book is plain and dark.

**3. Send the photos to the Mac**, with AirDrop for example, and put them in a folder named after the book.

**4. Run the command**

```bash
uv run scan-book ~/Downloads/my-book
```

The first run takes longer: it installs the dependencies (about 400 MB) and downloads the page detection model (about
5 MB). Everything stays in the project folder.

**5. Open the result**, in `livres/my-book/`:

| File | Content |
|---|---|
| `my-book.pdf` | The straightened pages, as images |
| `my-book.agl` | The Aglaïa project, with every processing step |

The original photos are never modified.

## Options

| Option | Effect |
|---|---|
| `--color` | Keep colour (black and white by default) |
| `--name "My book"` | Book name (folder name by default) |
| `--profile book_flat_x2` | Type of photos, see below |
| `--format a5` | Size of one page: `a4`, `a5` or `poche` (French paperback, 110 × 178 mm) |
| `--dpi 300` | True resolution of the photos, if known |
| `--force` | Rebuild an existing book from scratch; corrections made by hand in Aglaïa are lost |

Without `--profile`, the profile is chosen from the shape of the photos. It is displayed at the start.

| Photos | Curved pages | Flat pages |
|---|---|---|
| Two pages per photo | `book_curved_x2` (default for landscape photos) | `book_flat_x2` |
| One page per photo | `book_curved_x1` (can cut text, see Limits) | `book_flat_x1` (default for portrait photos) |
| Loose sheets | | `sheet_flat_x1` |

`book_curved_joint` is another straightening method for two-page photos, worth trying if lines stay curved.

## What the command does

1. Converts HEIC photos to JPEG, in a temporary folder.
2. Turns sideways and upside-down photos upright, from the direction of the text.
3. With one page per photo, crops the photo to the edges of the paper.
4. Estimates the DPI from the size of the letters. iPhones always write 72 dpi, which would throw the processing off.
5. Runs Aglaïa: splitting two-page photos, straightening, curve correction (curved page profiles only), black and white.
   Pages with a dark area stay in colour.
6. Lists the photos with a page missing from the book.

## Limits

- **No text**: the PDF holds images only. To search for words in it, run it through an OCR tool.
- **Two-page photos**: Aglaïa finds pages by their text. Full-page illustrations and blank pages are missing from the
  book, and decorative borders and page numbers can be cut. The photos with a missing page are listed at the end. With one
  page per photo, the whole page is kept.
- **Page edges not found** (page filling the whole photo, background of the same colour): the photo is kept whole, and its
  name is displayed. If it was tilted by more than 5°, or stays in colour, the page can stay crooked. Leave the table visible all around the
  page: without it, a printed frame can be taken for the edge of the paper, and the rest is cut.
- **Dark pages in black and white**: with one page per photo, a page that is dark or holds a
  dark block (white text on black, drawing) is kept as a colour photo, and its name is displayed. These pages make the
  PDF larger. With two pages per photo, their text can be lost: use `--color`.
- **Blank page in black and white**: it can fill up with small dots.
- **Curved pages, one page per photo**: lines stay slightly curved near the binding. `--profile book_curved_x1` flattens
  them, but it can cut the first letters of the lines: on a real book of 161 pages, about 20 were affected.
- **Fingers**: those holding the page stay visible.
- **Page order**: this is the alphabetical order of the files. Rename the photos if the series goes from `IMG_9999` to
  `IMG_0001`, or if the numbers have different lengths (`10.jpg` comes before `2.jpg`).
- **Photos with very little text**: their orientation cannot be checked. They are left as they are, and their names are
  displayed.

## Troubleshooting

**Broken letters, smudges or distorted pages**: this is usually the DPI. It is displayed at the start, and the estimate is
accurate to about 20%. Run again with the size of the book:

```bash
uv run scan-book ~/Downloads/my-book --format a5 --force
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
