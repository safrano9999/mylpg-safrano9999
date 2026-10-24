import csv
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from mylpg.catalog import merge_stations, nearby, parse_pois, parse_region, public_record, write_catalog
from mylpg.fetch import atomic_json
from mylpg.settings import settings

ID = '12345678-1234-1234-1234-123456789abc'
HTML = f'''<div class="station"><span class="station-name"><a href="https://www.mylpg.eu/stations/germany/station/Test-{ID}">Test Station</a></span><span class="station-address">Example Street 1</span><span class="station-postal-code">12345</span><span class="station-city">Example City</span><span class="station-price">LPG Price: 1.099 EUR/L (20.10.2026)</span><span class="station-status"><strong>20</strong><strong>21.10.2026.</strong></span></div>'''


def poi_zip():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('stations.csv', '8.6724,49.3988,"Test Station","Example Street 1 12345 Example City - myLPG.eu"\n9.6724,50.3988,"Other Station","Other Street 2 54321 Elsewhere - myLPG.eu"\n')
    return stream.getvalue()


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = settings.data_dir
        settings.data_dir = Path(self.tmp.name)

    def tearDown(self):
        settings.data_dir = self.old
        self.tmp.cleanup()

    def test_join_radius_null_prices_and_clean_export(self):
        rows = merge_stations(parse_pois(poi_zip()), parse_region(HTML, 'region'))
        self.assertEqual(len(rows), 2)
        current = settings.data_dir / 'archive' / '20261024T010203Z-1234abcd'
        current.mkdir(parents=True)
        write_catalog(current, rows)
        atomic_json(settings.data_dir / 'current.json', {'run_id': current.name})
        result = nearby(49.3988, 8.6724, 5, 'price')
        self.assertEqual(result['total_matches'], 1)
        station = result['stations'][0]
        self.assertEqual(station['station_id'], ID)
        self.assertEqual(station['price_eur_per_liter'], 1.099)
        self.assertEqual(station['price_reported_on'], '2026-10-20')
        self.assertEqual(station['distance_air_km'], 0)
        self.assertNotIn('source_url', station)
        with (current / 'stations.csv').open() as f:
            exported = list(csv.DictReader(f))
        self.assertNotIn('source_url', exported[0])
        self.assertFalse(any('http' in str(row) for row in exported))
        self.assertIsNone(next(r for r in rows if r['name'] == 'Other Station')['price_eur_per_liter'])
        self.assertEqual(nearby(49.3988, 8.6724, 5, max_price_age_days=0)['total_matches'], 0)

    def test_ambiguous_join_does_not_guess_coordinates(self):
        pois = parse_pois(poi_zip())
        pois.append(dict(pois[0], latitude=49.5))
        rows = merge_stations(pois, parse_region(HTML, 'region'))
        row = next(r for r in rows if r['station_id'] == ID)
        self.assertIsNone(row['latitude'])
        self.assertEqual(row['coordinate_match'], 'ambiguous')

    def test_bad_download_and_empty_parse_rejected(self):
        with self.assertRaises(ValueError):
            parse_pois(b'<html>not a zip</html>')
        with self.assertRaises(ValueError):
            parse_region('<html>maintenance</html>', 'region')

    def test_duplicate_station_ids_are_merged(self):
        rows = merge_stations(parse_pois(poi_zip()), parse_region(HTML, 'one') + parse_region(HTML, 'two'))
        self.assertEqual(sum(r['station_id'] == ID for r in rows), 1)
