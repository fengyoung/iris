"""Real PNG rendering checks, without models or remote services."""
import copy
import hashlib
import json
from unittest.mock import patch

import fitz
import pytest

from iris.broadcast_tracking.images import DetailImageRenderer, ImageRenderError
from iris.core.exceptions import IrisValueError


def snapshot(**extra):
    return {"verified": True, "title": "项目观察 · 检测日报", "conclusion": "本期通过率下降，需要核查样本结构。",
            "qualifications": ["仅比较同一口径；样本不足时不能断言异常。"],
            "finding_id": "finding-1", "plan_version": "v2", **extra}


def renderer(tmp_path, **kwargs):
    return DetailImageRenderer(cwd=tmp_path, artifacts_root="artifacts", **kwargs)


def test_real_png_dimensions_hash_chinese_and_immutable_snapshot(tmp_path):
    source = snapshot(warnings=["数据仅覆盖已确认群聊。"])
    original = copy.deepcopy(source)
    manifest = renderer(tmp_path).render(source)
    assert source == original
    assert manifest["warnings"] == source["warnings"]
    assert len(manifest["pages"]) == 1
    page = manifest["pages"][0]
    path = tmp_path / page["path"]
    pixmap = fitz.Pixmap(str(path))
    assert (pixmap.width, pixmap.height) == (1080, 1920)
    assert page["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "样本不足" in page["text"] and "数据仅覆盖" in page["text"]
    frozen = (tmp_path / manifest["snapshot_path"]).read_bytes()
    assert hashlib.sha256(frozen).hexdigest() == manifest["snapshot_hash"]
    assert json.loads(frozen) == original
    source["conclusion"] = "changed"
    assert json.loads((tmp_path / manifest["snapshot_path"]).read_bytes()) == original
    assert json.loads((tmp_path / manifest["manifest_path"]).read_text()) == manifest
    # At least some dark text pixels must be present in the body area.
    samples = pixmap.samples
    assert min(samples) < 80


def test_multiple_pages_keep_every_character_and_first_page_stands_alone(tmp_path):
    text = "每个业务周期都必须保留完整的证据与限定条件，不得静默裁切。" * 100
    manifest = renderer(tmp_path).render(snapshot(sections=[{"title": "分析详情", "text": text}]))
    assert len(manifest["pages"]) > 2
    assert "分析详情" not in manifest["pages"][0]["text"]
    rendered = "".join(page["text"].replace("\n", "") for page in manifest["pages"][1:])
    assert rendered == "分析详情" + text
    for page in manifest["pages"]:
        image = fitz.Pixmap(str(tmp_path / page["path"]))
        assert (image.width, image.height) == (1080, 1920)


def test_generations_never_overwrite_prior_images(tmp_path):
    service = renderer(tmp_path)
    first = service.render(snapshot())
    before = (tmp_path / first["pages"][0]["path"]).read_bytes()
    second = service.render(snapshot(conclusion="已经核验的新结论。"))
    assert first["manifest_path"] != second["manifest_path"]
    assert first["snapshot_hash"] != second["snapshot_hash"]
    assert (tmp_path / first["pages"][0]["path"]).read_bytes() == before


@pytest.mark.parametrize("change,match", [
    ({"verified": False}, "verified"),
    ({"conclusion": ""}, "non-empty"),
    ({"qualifications": "hidden"}, "list"),
    ({"sections": ["text"]}, "sections"),
    ({"conclusion": "限定" * 2000}, "first page"),
])
def test_invalid_snapshot_fails_before_publication(tmp_path, change, match):
    with pytest.raises(IrisValueError, match=match):
        renderer(tmp_path).render(snapshot(**change))
    assert not (tmp_path / "artifacts").exists()


def test_text_and_page_limits_fail_without_truncation(tmp_path):
    with pytest.raises(IrisValueError, match="text limit"):
        renderer(tmp_path, max_text_chars=5).render(snapshot())
    with pytest.raises(IrisValueError, match="page limit"):
        renderer(tmp_path, max_pages=1).render(snapshot(sections=[{"title": "详情", "text": "证据"}]))


def test_root_and_symlink_confinement(tmp_path):
    with pytest.raises(IrisValueError, match="inside cwd"):
        DetailImageRenderer(cwd=tmp_path, artifacts_root="../outside")
    service = renderer(tmp_path)
    (tmp_path / "artifacts").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(IrisValueError, match="escaped"):
        service.render(snapshot())


def test_missing_font_is_explicit(tmp_path):
    with pytest.raises(ImageRenderError, match="font"):
        renderer(tmp_path, font_path=tmp_path / "missing-font.ttf").render(snapshot())


def test_missing_glyph_is_explicit(tmp_path):
    with pytest.raises(ImageRenderError, match="character"):
        renderer(tmp_path).render(snapshot(conclusion="unsupported \U0010ffff"))


def test_partial_generation_has_no_manifest(tmp_path):
    with patch("iris.broadcast_tracking.images.os.replace", side_effect=OSError("disk failure")):
        with pytest.raises(ImageRenderError, match="disk failure"):
            renderer(tmp_path).render(snapshot())
    generations = list((tmp_path / "artifacts").iterdir())
    assert len(generations) == 1
    assert not (generations[0] / "manifest.json").exists()
