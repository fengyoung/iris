"""Image failures consume a shared durable budget, including restart."""
from unittest.mock import Mock

from iris.broadcast_tracking.extraction import ImageExtractor
from iris.llm import LLMProviderError


class Ledger:
    def __init__(self):
        self.rows = []

    def list_attempts(self, job, image):
        return list(self.rows)

    def reserve_attempt(self, job, image, payload):
        assert len(self.rows) < 3
        row = {"id": str(len(self.rows)), "payload": payload, "status": "pending"}
        self.rows.append(row)
        return row

    def finish_attempt(self, aid, *, status, result):
        self.rows[int(aid)].update(status=status, result=result)


def setup_extractor(tmp_path):
    path = tmp_path / "sample.png"
    path.write_bytes(b"fixture-image")
    service = Mock()
    service.routing_candidates.return_value = [
        {"role": "adv", "model_id": str(i)} for i in range(5)
    ]
    ledger = Ledger()
    return ImageExtractor(service, ledger), service, ledger, path


def test_failure_switch_and_resume_without_repeating_success(tmp_path):
    ex, service, ledger, path = setup_extractor(tmp_path)
    service.generate_multimodal_as.side_effect = [LLMProviderError("offline"), '{"count": 3}']
    kwargs = dict(mime_type="image/png", prompt="extract", validate=lambda x: {"counts_usable": True})
    first = ex.extract("job", "image", path, **kwargs)
    assert first["status"] == "validated"
    assert len(ledger.rows) == 2
    again = ImageExtractor(service, ledger).extract("job", "image", path, **kwargs)
    assert again == first
    assert service.generate_multimodal_as.call_count == 2
    assert all(c.kwargs["max_retries"] == 0 for c in service.generate_multimodal_as.call_args_list)
    assert all("temperature" not in c.kwargs for c in service.generate_multimodal_as.call_args_list)


def test_crashed_reservation_counts_toward_limit(tmp_path):
    ex, service, ledger, path = setup_extractor(tmp_path)
    ledger.reserve_attempt("job", "image", {"role": "adv", "model_id": "0"})
    service.generate_multimodal_as.return_value = "truncated json"
    result = ex.extract("job", "image", path, mime_type="image/png", prompt="extract",
                        validate=lambda x: {"counts_usable": False})
    assert result["status"] == "blocked"
    assert result["attempt_count"] == 3
    assert service.generate_multimodal_as.call_count == 2
    assert [c.args[1] for c in service.generate_multimodal_as.call_args_list] == ["1", "2"]


def test_valid_counts_with_source_warning_do_not_trigger_retry(tmp_path):
    ex, service, ledger, path = setup_extractor(tmp_path)
    service.generate_multimodal_as.return_value = '{"direct":165,"total":229,"rate":72.0}'
    result = ex.extract("job", "image", path, mime_type="image/png", prompt="extract",
                        validate=lambda x: {"counts_usable": True, "warnings": ["source_rate_mismatch"]})
    assert result["validation"]["warnings"] == ["source_rate_mismatch"]
    assert service.generate_multimodal_as.call_count == 1
