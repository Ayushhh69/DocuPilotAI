import os
import unittest
from unittest.mock import patch
from apps.api.hardening import response_headers
from apps.api.visuals import unicorn_project_id


class VisualConfigurationTests(unittest.TestCase):
    def test_only_an_explicit_valid_scene_id_enables_the_remote_scene_origins(self):
        for value in ('','https://example.com/scene','id; script-src *','short'):
            with self.subTest(value=value),patch.dict(os.environ,{'UNICORN_PROJECT_ID':value}):
                self.assertIsNone(unicorn_project_id())
                self.assertIn("connect-src 'self';",response_headers('/',True)['Content-Security-Policy'])
        with patch.dict(os.environ,{'UNICORN_PROJECT_ID':'DocuPilotScene12345'}):
            self.assertEqual(unicorn_project_id(),'DocuPilotScene12345')
            policy=response_headers('/',True)['Content-Security-Policy']
            self.assertIn("connect-src 'self' https://assets.unicorn.studio",policy)
            self.assertIn("script-src 'self' 'wasm-unsafe-eval';",policy)
            self.assertNotIn('unsafe-eval',policy.replace('wasm-unsafe-eval',''))
            self.assertNotIn('*',policy)
            self.assertNotIn('Content-Security-Policy',response_headers('/',False))
