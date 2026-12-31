import unittest
from engines.model_3d.detail_review import Review
class DetailReviewTests(unittest.TestCase):
    def test_approval_requires_all_dimensions_and_no_defects(self):
        data=dict(proportions=5,stones=5,settings=5,materials=5,side_back=5,defects=[],uncertain=[],accept=True)
        self.assertTrue(Review(**data).passed())
        self.assertFalse(Review(**dict(data,settings=3)).passed())
        self.assertFalse(Review(**dict(data,defects=["Missing rim"])).passed())
        self.assertFalse(Review(**dict(data,accept=False)).passed())
