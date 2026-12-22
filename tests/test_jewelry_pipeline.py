import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

from engines.model_3d.preprocess import prepare_views, read_mask
from engines.model_3d.segmentation import segment_photo
from engines.storyboard_chat.engine import analyze_scan_coverage
from gateway.core.remote_engines import run_build_3d


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.views = []
        self.mask = np.zeros((480, 480), dtype=np.uint8)
        self.mask[80:400, 80:400] = 255
        self.mask[200:250, 200:250] = 0  # Jewelry opening must survive.
        self.mask[30:70, 240:242] = 255  # Fine disconnected detail must survive.
        Image.fromarray(self.mask).save(self.root / 'mask.png')
        for i in range(12):
            pixels = np.random.default_rng(i).integers(0, 256, (480, 480, 3), dtype=np.uint8)
            path = self.root / f'{i}.png'
            Image.fromarray(pixels).save(path)
            self.views.append({'path': str(path), 'mask_path': str(self.root / 'mask.png')})

    def tearDown(self):
        self.tmp.cleanup()

    def test_preserves_pixels_holes_and_fine_parts(self):
        report = prepare_views(self.views, self.root / 'stage')
        self.assertEqual(len(report['accepted']), 12)
        np.testing.assert_array_equal(np.asarray(Image.open(self.views[0]['path'])), np.asarray(Image.open(self.root / 'stage/img_000.png')))
        np.testing.assert_array_equal(self.mask, np.asarray(Image.open(self.root / 'stage/img_000_mask.png')))

    def test_duplicates_are_not_reintroduced_to_meet_minimum(self):
        self.views[-1] = self.views[0]
        with self.assertRaisesRegex(ValueError, '11 usable'):
            prepare_views(self.views, self.root / 'stage')

    def test_corrupt_input_is_rejected(self):
        Path(self.views[0]['path']).write_bytes(b'not an image')
        with self.assertRaisesRegex(ValueError, '11 usable'):
            prepare_views(self.views, self.root / 'stage')

    def test_missing_mask_never_falls_back_to_unmasked(self):
        self.views[0].pop('mask_path')
        with self.assertRaisesRegex(ValueError, 'approve the jewelry mask'):
            prepare_views(self.views, self.root / 'stage')

    def test_wrong_size_mask_is_rejected(self):
        Image.new('L', (10, 10), 255).save(self.root / 'wrong.png')
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            read_mask(self.root / 'wrong.png', (480, 480))

    def test_empty_and_full_masks_are_rejected(self):
        for value in (0, 255):
            Image.new('L', (480, 480), value).save(self.root / 'wrong.png')
            with self.assertRaisesRegex(ValueError, 'exclude background'):
                read_mask(self.root / 'wrong.png', (480, 480))

    def test_remote_build_transports_masks_and_all_views(self):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {'glb_base64': base64.b64encode(b'test').decode(), 'info': {'masked': True}}
        with patch('gateway.core.remote_engines._execution_url', return_value='http://engine'), patch('gateway.core.remote_engines.httpx.Client') as client:
            client.return_value.__enter__.return_value.post.return_value = response
            run_build_3d(self.views, self.root / 'result.glb')
            payload = client.return_value.__enter__.return_value.post.call_args.kwargs['json']
            self.assertEqual(len(payload['views']), 12)
            self.assertEqual(base64.b64decode(payload['views'][0]['mask_base64']), (self.root / 'mask.png').read_bytes())
            self.assertGreater(client.call_args.kwargs['timeout'], 1200)


class GuidanceTests(unittest.TestCase):
    def test_orientation_and_count_never_certify_scan(self):
        frames = [{'angle': 'top', 'azimuth_deg': i * 15, 'elevation_deg': 60} for i in range(80)]
        with patch('engines.storyboard_chat.engine.setting', return_value=''):
            result = analyze_scan_coverage('necklace', '', frames)
        self.assertFalse(result['ready'])
        self.assertEqual(result['coverage_pct'], 0)
        self.assertEqual(result['covered_views'], [])

    def test_exclude_only_prompt_is_rejected_before_loading_model(self):
        with self.assertRaisesRegex(ValueError, 'keep point'):
            segment_photo(Path('unused'), [{'x': .5, 'y': .5, 'label': 0}], Path('unused'))

    def test_nonfinite_prompt_is_rejected(self):
        with self.assertRaises(ValueError):
            segment_photo(Path('unused'), [{'x': float('nan'), 'y': .5, 'label': 1}], Path('unused'))


class ProductWorkflowTests(unittest.TestCase):
    def test_upload_preserves_decoded_pixels_as_png(self):
        import io
        from uuid import uuid4
        from gateway.products import router as products
        raw = io.BytesIO()
        pixels = np.random.default_rng(2).integers(0, 256, (20, 20, 3), dtype=np.uint8)
        Image.fromarray(pixels).save(raw, format='PNG')
        with patch.object(products, 'db'), patch.object(products.storage, 'put_bytes') as store:
            products._save_photo(uuid4(), uuid4(), raw.getvalue(), 'photo.png', 'other')
        key, data = store.call_args.args
        self.assertTrue(key.endswith('.png'))
        np.testing.assert_array_equal(np.asarray(Image.open(io.BytesIO(data))), pixels)

    def test_stale_mask_approval_requires_new_review(self):
        from uuid import uuid4
        from fastapi import HTTPException
        from gateway.products import router as products
        connection = MagicMock()
        connection.execute.return_value.fetchone.return_value = None
        with patch.object(products, 'db') as db, patch.object(products, '_photo_row'):
            db.return_value.__enter__.return_value = connection
            with self.assertRaises(HTTPException) as error:
                products.approve_photo_mask(uuid4(), uuid4(), products.MaskApproval(revision='old-mask.png'), uuid4())
        self.assertEqual(error.exception.status_code, 409)

    def test_no_model_cannot_be_confirmed(self):
        from uuid import uuid4
        from fastapi import HTTPException
        from gateway.products import router as products
        with patch.object(products, 'db') as db, patch.object(products, '_require_product', return_value=(None, 'ring', '', 'photos_uploaded', False)):
            db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = None
            with self.assertRaises(HTTPException) as error:
                products.confirm_product(uuid4(), uuid4())
        self.assertEqual(error.exception.status_code, 409)


if __name__ == '__main__':
    unittest.main()
