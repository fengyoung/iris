"""Public boundary for safe, offline Markdown/Feishu conversion.

Unknown, lossy and out-of-scope constructs raise CodecError rather than
producing partial output. These functions perform no network or file writes.
"""

from xml.etree import ElementTree as ET

from .codec_local import CodecError, Document, image_ext, load_document, render_local
from .codec_encode import canonical_xml, write_xml
from .codec_decode import read_xml
from .codec_table import comparison_xml


def validate_document(doc: Document) -> None:
    """Check image integrity and renderability without staging or uploading."""
    body = ET.fromstring("<root>" + canonical_xml(doc) + "</root>")
    for image in body.iter("img"):
        file_name = image.attrib.pop("path").rsplit("/", 1)[-1]
        image.set("token", file_name.split(".", 1)[0])
    # Exercise the very same return leg off-line. A Markdown construct that
    # cannot survive it must block preview, not fail after a real overwrite.
    read_xml(
        "".join(ET.tostring(el, encoding="unicode") for el in body),
        doc.images.__getitem__,
    )


def equivalent(a: Document, b: Document) -> bool:
    """Compare block semantics after canonical Markdown projection."""
    return comparison_xml(canonical_xml(a)) == comparison_xml(canonical_xml(b))


__all__ = [
    "CodecError",
    "Document",
    "image_ext",
    "load_document",
    "render_local",
    "read_xml",
    "write_xml",
    "validate_document",
    "equivalent",
]
