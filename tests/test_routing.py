import unittest
from unittest.mock import AsyncMock, patch
import httpx
from mylpg.routing import road_distance
from mylpg.settings import settings


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_google_and_waze_units_are_preserved(self):
        saved = settings.model_dump()
        try:
            settings.litellm_bearer = 'test-only'
            settings.google_server_id = 'google-id'
            settings.waze_server_id = 'waze-id'
            for provider, data in [('google', {'routes': [{'distanceMeters': 3500, 'duration': '490s', 'staticDuration': '700s'}]}),
                                   ('waze', {'distance_km': 3.5, 'duration_minutes': 9})]:
                import json
                client = AsyncMock()
                client.post.return_value = httpx.Response(200, request=httpx.Request('POST', 'http://test/'), json={
                    'content': [{'type': 'text', 'text': json.dumps(data)}]})
                context = AsyncMock()
                context.__aenter__.return_value = client
                with patch('mylpg.routing.httpx.AsyncClient', return_value=context):
                    result = await road_distance(49, 8, 49.1, 8.1, provider)
                self.assertEqual(result['distance_road_km'], 3.5)
                self.assertEqual(result['duration_seconds'], 490 if provider == 'google' else 540)
                body = client.post.call_args.kwargs['json']
                self.assertEqual(body['server_id'], 'google-id' if provider == 'google' else 'waze-id')
        finally:
            for key, value in saved.items():
                setattr(settings, key, value)

    async def test_unconfigured_provider_does_not_invent_road_distance(self):
        saved = settings.litellm_bearer
        settings.litellm_bearer = ''
        try:
            with self.assertRaises(ValueError):
                await road_distance(49, 8, 49.1, 8.1)
        finally:
            settings.litellm_bearer = saved
