import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import trimesh
from pydantic import ValidationError
from fastapi import HTTPException
from gateway.core.procedural_spec import ProceduralSpec
from engines.model_3d.procedural import generate_procedural
from gateway.products import router as products


def specification(**changes):
    data = dict(template='oval_pendant', width_mm={'value': 25, 'source': 'measured'}, height_mm={'value': 35}, depth_mm={'value': 1}, layout_reviewed=True)
    return ProceduralSpec.model_validate({**data, **changes})


class ProceduralTests(unittest.TestCase):
    def test_export_dimensions_stones_and_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'pendant.glb'
            info = generate_procedural(specification(stone_count=12), target)
            scene = trimesh.load(target, force='scene')
            self.assertEqual(len(scene.geometry), 13)
            self.assertAlmostEqual(scene.extents[0], .025, places=6)
            self.assertAlmostEqual(scene.extents[1], .035, places=6)
            self.assertIn('height_mm', info['estimated_dimensions'])
            self.assertNotIn('width_mm', info['estimated_dimensions'])
            self.assertFalse(info['photo_reconstructed'])
            self.assertEqual(scene.metadata['method'], 'procedural')

    def test_hoop_has_hole_and_closed_surface(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'hoop.glb'
            generate_procedural(specification(template='hoop'), target)
            mesh = next(iter(trimesh.load(target, force='scene').geometry.values()))
            self.assertTrue(mesh.is_watertight)
            self.assertEqual(mesh.euler_number, 0)
            self.assertEqual(len(mesh.split()), 1)

    def test_bad_or_unreviewed_specs_fail(self):
        for changes in [dict(layout_reviewed=False), dict(width_mm={'value': float('nan')}), dict(stone_count=80, stone_diameter_mm={'value': 10}), dict(template='hoop', band_mm={'value': 20}), dict(template='hoop', stone_count=1), dict(stone_count=2.5)]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                specification(**changes)

    def test_confirmation_requires_explicit_acceptance(self):
        with patch.object(products, 'db') as db, patch.object(products, '_require_product', return_value=(None, 'pendant', '', 'model_ready', False)), patch.object(products.storage, 'exists', return_value=True):
            db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = ('model.glb', {'method': 'procedural'})
            with self.assertRaises(HTTPException) as error:
                products.confirm_product(uuid4(), uuid4())
            self.assertEqual(error.exception.status_code, 409)
            result = products.confirm_product(uuid4(), uuid4(), products.ModelApproval(accepts_approximation=True))
            self.assertTrue(result['confirmed'])

    def test_production_bridge_never_loads_local_geometry(self):
        from gateway.core import remote_engines
        with patch.object(remote_engines, 'mac_engine_url', return_value=''), patch.object(remote_engines, 'test_mode', return_value=False):
            with self.assertRaisesRegex(RuntimeError, 'MAC_ENGINE_URL'):
                remote_engines.run_procedural(specification().model_dump(), Path('unused'))


class AdvisorTests(unittest.TestCase):
    def test_ai_dimensions_cannot_be_marked_measured_or_preapproved(self):
        from gateway.products.procedural_advisor import propose_template
        draft = specification().model_dump()
        with patch('gateway.products.procedural_advisor._complete', return_value='unused'), patch('gateway.products.procedural_advisor._parse_json', return_value={'supported': True, 'specification': draft}):
            result = propose_template('pendant', '', [])
        self.assertFalse(result['specification']['layout_reviewed'])
        self.assertEqual(result['specification']['width_mm']['source'], 'estimated')
        with self.assertRaises(ValidationError):
            ProceduralSpec.model_validate(result['specification'])

    def test_unsupported_shape_has_no_geometry_parameters(self):
        from gateway.products.procedural_advisor import propose_template
        with patch('gateway.products.procedural_advisor._complete', return_value='unused'), patch('gateway.products.procedural_advisor._parse_json', return_value={'supported': False, 'reason': 'Irregular filigree'}):
            result = propose_template('brooch', '', [])
        self.assertFalse(result['supported'])
        self.assertNotIn('specification', result)
