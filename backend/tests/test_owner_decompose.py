"""Optional integration against Claude's real package, supplied as a separate dependency."""

from copy import deepcopy
import importlib.util
import unittest

from . import test_api as api_harness


@unittest.skipUnless(importlib.util.find_spec('decompose'), 'Provide the owner decompose package on PYTHONPATH')
class OwnerDecomposeTests(unittest.TestCase):
    setUp = api_harness.APITests.setUp
    close = api_harness.APITests.close
    request = api_harness.APITests.request
    wait = api_harness.APITests.wait
    generate = api_harness.APITests.generate

    def configure_owner(self):
        self.service.settings.update(decomposition_callable='backend.owner_adapters:decompose_local',
                                     compositor_callable='backend.owner_adapters:decompose_export')

    def test_actual_owner_decomposition_assets_and_owner_ops_export(self):
        self.configure_owner()
        self.generate()
        _, version = self.request('GET', self.path + '/manifest')
        manifest = version['manifest']
        native = manifest['semantic']['owner_manifest']['owner_project']
        self.assertEqual(native['schema'], 'unflat.project/0.1')
        self.assertTrue(native['decomposition']['source_unchanged'])
        self.assertTrue(any(layer['kind'] == 'background' for layer in manifest['layers']))
        self.assertTrue(any(asset.get('owner_path') == 'media/background_plate.mp4' for asset in manifest['assets']))
        objects = [layer for layer in native['layers'] if layer['kind'] == 'object']
        op = ({'op': 'move', 'layer_id': objects[0]['layer_id'], 'dx': 5, 'dy': 0} if objects else
              {'op': 'lock', 'layer_id': native['layers'][0]['layer_id']})
        manifest['editor'] = {'layer_edits': [op]}
        status, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': manifest})
        self.assertEqual(status, 201)
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 45})
        exported = self.wait(job['id'], timeout=45)
        self.assertEqual(exported['state'], 'completed', exported)
        self.assertTrue(exported['result']['technical_qc']['technical_pass'])
        self.assertEqual(exported['result']['acceptance'], 'pending_core')

    def test_owner_adapter_rejects_raw_replacement_paths(self):
        self.configure_owner()
        self.generate()
        _, version = self.request('GET', self.path + '/manifest')
        layer = version['manifest']['layers'][0]
        version['manifest']['editor'] = {'layer_edits': [{'op': 'replace', 'layer_id': layer['layer_id'],
                                                         'asset_uri': 'C:/not-a-registered-source.png'}]}
        _, saved = self.request('PUT', self.path + '/manifest', {'base_version': version['id'], 'manifest': version['manifest']})
        _, job = self.request('POST', self.path + '/jobs', {'kind': 'export', 'base_version': saved['id'], 'timeout_s': 30})
        exported = self.wait(job['id'])
        self.assertEqual(exported['state'], 'blocked')
        self.assertEqual(exported['error']['code'], 'unsafe_replacement')
