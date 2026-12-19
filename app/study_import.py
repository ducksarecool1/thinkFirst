# Read notes from files

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from app.study_sets import MAX_SOURCE_CHARS

FILE_TYPES = [
    ("Notes", "*.md *.markdown *.txt *.pdf *.docx"),
    ("Markdown", "*.md *.markdown"),
    ("Text", "*.txt"),
    ("PDF", "*.pdf"),
    ("Word", "*.docx"),
]
MAX_FILE_BYTES = 20 * 1024 * 1024
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ImportProblem(Exception):
    """Unusable notes file"""


# Read notes file
def read_notes(path: str | Path) -> tuple[str, bool]:
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ImportProblem(f"Couldn't open {path.name}.") from exc
    if size > MAX_FILE_BYTES:
        raise ImportProblem(f"{path.name} is over 20 MB. Try a shorter file or paste a section.")
    if suffix in (".md", ".markdown", ".txt"):
        text = _read_text(path)
    elif suffix == ".pdf":
        text = _read_pdf(path)
    elif suffix == ".docx":
        text = _read_docx(path)
    else:
        raise ImportProblem("Use a .md, .txt, .pdf or .docx file.")
    text = _tidy(text)
    if len(text) < 40:
        raise ImportProblem(
            f"{path.name} has almost no text in it."
            + (" A scanned PDF has pictures of pages, not text." if suffix == ".pdf" else "")
        )
    cut = len(text) > MAX_SOURCE_CHARS
    return text[:MAX_SOURCE_CHARS], cut


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        # Warning, utf-16 decodes almost anything
        if "\x00" not in text:
            return text
    raise ImportProblem(f"Couldn't read the text in {path.name}.")


def _read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise ImportProblem(
            "Reading PDFs needs the pypdf package: python -m pip install -r requirements.txt"
        ) from exc
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ImportProblem(f"{path.name} is password protected.")
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
            if sum(len(p) for p in pages) > MAX_SOURCE_CHARS:
                break
    except (PdfReadError, OSError, ValueError) as exc:
        raise ImportProblem(f"Couldn't read {path.name}. It may be damaged.") from exc
    return "\n\n".join(pages)


def _read_docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            document = archive.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ImportProblem(f"Couldn't read {path.name}. Save it again as .docx.") from exc
    root = ElementTree.fromstring(document)
    lines = []
    for paragraph in root.iter(f"{WORD}p"):
        pieces = []
        for node in paragraph.iter():
            if node.tag == f"{WORD}t":
                pieces.append(node.text or "")
            elif node.tag == f"{WORD}tab":
                pieces.append("\t")
        text = "".join(pieces).strip()
        if not text:
            lines.append("")
            continue
        style = paragraph.find(f"{WORD}pPr/{WORD}pStyle")
        name = (style.get(f"{WORD}val") or "").lower() if style is not None else ""
        listed = paragraph.find(f"{WORD}pPr/{WORD}numPr") is not None
        heading = re.match(r"heading(\d)", name)
        if name == "title":
            lines.append(f"# {text}")
        elif heading:
            lines.append(f"{'#' * min(6, int(heading.group(1)) + 1)} {text}")
        elif listed or "list" in name:
            lines.append(f"- {text}")
        else:
            lines.append(text)
    return "\n".join(lines)


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
