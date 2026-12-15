"""Extract explicitly selected briefing pages locally with resource limits."""

from .materials import MaterialIndex, MAX_TEXT_CHARS


def read_briefing_file(path, max_bytes, max_pages):
    if not path.is_file() or path.stat().st_size > max_bytes:
        raise ValueError("material_size")
    suffix = path.suffix.casefold()
    if suffix == ".pdf":
        import fitz

        result = []
        count = 0
        with fitz.open(path) as document:
            if document.needs_pass or len(document) > max_pages:
                raise ValueError("material_pages")
            for i, page in enumerate(document):
                text = page.get_text()
                count += len(text)
                if count > MAX_TEXT_CHARS:
                    raise ValueError("material_text_limit")
                result.append((i + 1, text))
        return result
    if suffix == ".docx":
        text = MaterialIndex._read_docx(path)
    elif suffix in {".txt", ".md", ".markdown"}:
        with path.open(encoding="utf-8-sig") as stream:
            text = stream.read(MAX_TEXT_CHARS + 1)
    else:
        raise ValueError("material_type")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError("material_text_limit")
    return [(None, text[i : i + 2000]) for i in range(0, len(text), 2000)]
