import unittest
import os
import shutil
import tempfile
import base64
from fastapi.testclient import TestClient

from server import (
    app,
    get_photo_tier,
    get_tier_label,
    normalize_filename_with_tier,
    list_template_photos,
    get_template_folder,
    TEMPLATE_IMAGES_DIR
)
from image_mutator import order_tiered_images


class TestTieredPhotos(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.test_tpl = "Test_Tiered_Template_XYZ"
        self.folder = get_template_folder(self.test_tpl)

    def tearDown(self):
        if os.path.exists(self.folder):
            shutil.rmtree(self.folder, ignore_errors=True)

    def test_tier_identification_and_normalization(self):
        self.assertEqual(get_photo_tier("t1_phong_ngu.jpg"), "tier1")
        self.assertEqual(get_photo_tier("tier1_view_dep.png"), "tier1")
        self.assertEqual(get_photo_tier("t3_wc_nhatam.jpg"), "tier3")
        self.assertEqual(get_photo_tier("tier3_toilet.jpeg"), "tier3")
        self.assertEqual(get_photo_tier("t2_phong_khach.jpg"), "tier2")
        self.assertEqual(get_photo_tier("bep_an.jpg"), "tier2")

        # Normalization
        self.assertEqual(normalize_filename_with_tier("phong_ngu.jpg", "tier1"), "t1_phong_ngu.jpg")
        self.assertEqual(normalize_filename_with_tier("t2_phong_ngu.jpg", "tier1"), "t1_phong_ngu.jpg")
        self.assertEqual(normalize_filename_with_tier("t1_phong_ngu.jpg", "tier3"), "t3_phong_ngu.jpg")
        self.assertEqual(normalize_filename_with_tier("toilet.jpg", "tier3"), "t3_toilet.jpg")

    def test_tiered_sorting_in_list_template_photos(self):
        # Create dummy files: 2 in tier 3, 2 in tier 1, 3 in tier 2
        fnames = [
            "t3_wc_1.jpg",
            "t2_bep.jpg",
            "t1_dep_1.jpg",
            "t3_wc_2.jpg",
            "t1_dep_2.jpg",
            "t2_phong_khach.jpg",
            "khong_tien_to.jpg"
        ]
        for fn in fnames:
            p = os.path.join(self.folder, fn)
            with open(p, "w") as f:
                f.write("test")

        photos = list_template_photos(self.test_tpl)
        self.assertEqual(len(photos), 7)

        # First 2 must be Tier 1
        self.assertEqual(photos[0]["tier"], "tier1")
        self.assertEqual(photos[1]["tier"], "tier1")
        self.assertTrue(photos[0]["filename"].startswith("t1_"))
        self.assertTrue(photos[1]["filename"].startswith("t1_"))

        # Middle 3 must be Tier 2
        self.assertEqual(photos[2]["tier"], "tier2")
        self.assertEqual(photos[3]["tier"], "tier2")
        self.assertEqual(photos[4]["tier"], "tier2")

        # Last 2 must be Tier 3 (WC)
        self.assertEqual(photos[5]["tier"], "tier3")
        self.assertEqual(photos[6]["tier"], "tier3")
        self.assertTrue(photos[5]["filename"].startswith("t3_"))
        self.assertTrue(photos[6]["filename"].startswith("t3_"))

    def test_tiered_rotation_order_across_groups(self):
        # Setup: 4 tier 1 (đẹp), 4 tier 2 (thường), 2 tier 3 (WC)
        t1_files = [os.path.join(self.folder, f"t1_anh_{i}.jpg") for i in range(1, 5)]
        t2_files = [os.path.join(self.folder, f"t2_anh_{i}.jpg") for i in range(1, 5)]
        t3_files = [os.path.join(self.folder, f"t3_wc_{i}.jpg") for i in range(1, 3)]

        for p in t1_files + t2_files + t3_files:
            with open(p, "w") as f:
                f.write("fake")

        all_paths = t1_files + t2_files + t3_files

        # Group 0: Cover must be t1_anh_1, WC must be at end
        g0 = order_tiered_images(all_paths, group_index=0)
        self.assertEqual(os.path.basename(g0[0]), "t1_anh_1.jpg")
        self.assertEqual(os.path.basename(g0[-2]), "t3_wc_1.jpg")
        self.assertEqual(os.path.basename(g0[-1]), "t3_wc_2.jpg")

        # Group 1: Cover rotates to t1_anh_2, WC rotates at end
        g1 = order_tiered_images(all_paths, group_index=1)
        self.assertEqual(os.path.basename(g1[0]), "t1_anh_2.jpg")
        self.assertEqual(os.path.basename(g1[-2]), "t3_wc_2.jpg")
        self.assertEqual(os.path.basename(g1[-1]), "t3_wc_1.jpg")

        # Group 2: Cover rotates to t1_anh_3
        g2 = order_tiered_images(all_paths, group_index=2)
        self.assertEqual(os.path.basename(g2[0]), "t1_anh_3.jpg")

        # Group 3: Cover rotates to t1_anh_4
        g3 = order_tiered_images(all_paths, group_index=3)
        self.assertEqual(os.path.basename(g3[0]), "t1_anh_4.jpg")

        # In all groups, WC photos are NEVER in the first 4 slots!
        for gi, g in enumerate([g0, g1, g2, g3]):
            first_four = [os.path.basename(p) for p in g[:4]]
            for f in first_four:
                self.assertFalse("wc" in f, f"Group {gi} has WC in front: {first_four}")

    def test_api_upload_and_move_tier(self):
        b64 = "data:image/png;base64," + base64.b64encode(b"testimagecontent").decode("utf-8")

        # 1. Upload to Tier 1
        res = self.client.post("/api/template/photos", json={
            "template_name": self.test_tpl,
            "images": [{"filename": "cover_master.jpg", "data_base64": b64, "tier": "tier1"}],
            "tier": "tier1"
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(len(data["tiered"]["tier1"]), 1)
        self.assertEqual(data["tiered"]["tier1"][0]["filename"], "t1_cover_master.jpg")

        # 2. Upload to Tier 3
        res3 = self.client.post("/api/template/photos", json={
            "template_name": self.test_tpl,
            "images": [{"filename": "toilet_luxury.jpg", "data_base64": b64, "tier": "tier3"}],
            "tier": "tier3"
        })
        self.assertEqual(res3.status_code, 200)
        data3 = res3.json()
        self.assertEqual(data3["count"], 2)
        self.assertEqual(len(data3["tiered"]["tier3"]), 1)
        self.assertEqual(data3["tiered"]["tier3"][0]["filename"], "t3_toilet_luxury.jpg")

        # 3. Move photo from Tier 1 to Tier 2
        move_res = self.client.post("/api/template/photos/move-tier", json={
            "template_name": self.test_tpl,
            "filename": "t1_cover_master.jpg",
            "target_tier": "tier2"
        })
        self.assertEqual(move_res.status_code, 200)
        move_data = move_res.json()
        self.assertEqual(move_data["new_filename"], "t2_cover_master.jpg")
        self.assertEqual(len(move_data["tiered"]["tier1"]), 0)
        self.assertEqual(len(move_data["tiered"]["tier2"]), 1)
        self.assertEqual(len(move_data["tiered"]["tier3"]), 1)


if __name__ == "__main__":
    unittest.main()
