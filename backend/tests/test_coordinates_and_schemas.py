import pytest
from app.schemas.schemas import GeoJSONPolygon
from app.services.geocoding import (
    compute_polygon_metrics,
    make_coordinate_box_polygon,
    parse_coordinate_string,
)


def test_parse_decimal_and_dms_coordinates():
    lat, lon = parse_coordinate_string("37.4220, -122.0841")
    assert lat == pytest.approx(37.4220, abs=1e-5)
    assert lon == pytest.approx(-122.0841, abs=1e-5)

    lat2, lon2 = parse_coordinate_string("48°51'30\"N 2°17'40\"E")
    assert 48.85 < lat2 < 48.86
    assert 2.29 < lon2 < 2.30


def test_reject_out_of_bounds_coordinates():
    with pytest.raises(ValueError):
        parse_coordinate_string("95.0, 10.0")
    with pytest.raises(ValueError):
        parse_coordinate_string("10.0, 185.0")


def test_polygon_validation_and_utm_metrics():
    poly = make_coordinate_box_polygon(37.4220, -122.0841, half_size_m=50.0)
    validated = GeoJSONPolygon(**poly)
    assert validated.type == "Polygon"

    metrics = compute_polygon_metrics(poly)
    # 100m x 100m box = ~10,000 m²
    assert 9800.0 <= metrics["area_sqm"] <= 10200.0
    assert 390.0 <= metrics["perimeter_m"] <= 410.0
    assert metrics["utm_epsg"] == 32610
