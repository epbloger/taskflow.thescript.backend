from datetime import date

import pytest

from app.api.common import period_overlap_filter
from app.calculators.dwell_time import DwellTimeCalculator
from app.errors import AnalyticsError, error_body, normalized_metadata, validate_period
from app.infrastructure.core_reader import CoreReader


def test_period_validation_rejects_reversed_and_future_periods() -> None:
    with pytest.raises(AnalyticsError) as reversed_period:
        validate_period(date(2026, 12, 10), date(2026, 12, 1))
    assert reversed_period.value.status_code == 400
    with pytest.raises(AnalyticsError) as future_period:
        validate_period(date.today().replace(day=min(date.today().day + 1, 28)), None)
    assert future_period.value.status_code == 400
    validate_period(date(2020, 1, 1), date(2020, 1, 31))


def test_error_dto_omits_optional_details_and_normalizes_metadata() -> None:
    assert error_body(404, "Missing") == {"error": {"code": 404, "message": "Missing"}}
    assert error_body(400, "Bad", {"field": "period"})["error"]["details"] == {"field": "period"}
    assert normalized_metadata({"x": 1}) == {"x": 1}
    assert normalized_metadata(None) is None
    assert normalized_metadata("not-an-object") is None
    assert DwellTimeCalculator.metadata("[1,2]") == {}
    assert DwellTimeCalculator.metadata("invalid") == {}


def test_ktu_story_points_support_json_objects_and_numeric_strings() -> None:
    assert CoreReader.story_points('{"story_points":"8.5"}') == 8.5
    assert CoreReader.story_points('{"value":3}') == 3
    assert CoreReader.story_points("13") == 13
    assert CoreReader.story_points("invalid") is None
    assert CoreReader.story_points({"points": "-2"}) is None
    assert CoreReader.decimal_value(None) is None


def test_period_overlap_filter_has_expected_comparisons() -> None:
    from app.infrastructure.models import KtuRecord

    start = date(2026, 11, 12)
    end = date(2026, 11, 20)
    filters = period_overlap_filter(KtuRecord.period_start, KtuRecord.period_end, start, end)
    assert len(filters) == 2
    assert "period_end" in str(filters[0])
    assert "period_start" in str(filters[1])
