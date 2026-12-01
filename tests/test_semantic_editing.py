import unittest
import tempfile
import os
from pathlib import Path

import numpy as np

from semantic.compositor import replace_background, replace_background_frames
from semantic.video_io import composite_video
from semantic.protection import PreservationError, feather_outside_protection, preservation_metrics, require_preservation
from semantic.demo import run_demo
from semantic.tracking import tracking_manifest, vision_subject_regions
from semantic.targeted import FalVoidVideoInpainter, quad_masks_for_edit
from semantic.live import load_fal_key
from semantic.fal_sam import FalSamVideoSegmenter
from semantic.models import MaskSequence, SemanticLayer


class SemanticEditingTests(unittest.TestCase):
    def test_fal_key_loader_reads_only_fal_key_without_printing_it(self):
        previous = os.environ.pop("FAL_KEY", None)
        try:
            with tempfile.TemporaryDirectory() as directory:
                env_file = Path(directory) / ".env"
                env_file.write_text("OTHER=value\nFAL_KEY='test-key'\n")
                self.assertTrue(load_fal_key(env_file))
                self.assertEqual(os.environ["FAL_KEY"], "test-key")
        finally:
            if previous is None:
                os.environ.pop("FAL_KEY", None)
            else:
                os.environ["FAL_KEY"] = previous
    def test_demo_exports_video_masks_and_preservation_metrics(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            report = run_demo(Path(temporary_directory))

            self.assertTrue(Path(report["original_video"]).is_file())
            self.assertTrue(Path(report["edited_video"]).is_file())
            self.assertTrue(Path(report["masks"]).is_file())
            self.assertEqual(report["pre_encode"]["changed_protected_pixels"], 0)
            self.assertLessEqual(report["post_encode"]["max_channel_delta"], 12)

    def test_tracking_manifest_reports_timestamps_boxes_occlusions_and_identity_risk(self):
        layer = SemanticLayer.from_rles("product", "product", ["0 1 15", "16"], 4, 4, locked=True)

        report = tracking_manifest(layer, fps=10, model_scores=[0.9, 0.8])

        self.assertEqual(report[0].timestamp_seconds, 0.0)
        self.assertEqual(report[0].bbox_xywh, (0, 0, 1, 1))
        self.assertEqual(report[1].state, "occluded")
        self.assertLess(report[1].tracking_confidence, 0.8)

    def test_tracking_regions_match_kirill_normalized_subject_contract(self):
        layer = SemanticLayer.from_rles("product", "product", ["5 4 7"], 4, 4, locked=True)

        regions = vision_subject_regions(layer, fps=24)

        self.assertEqual(regions[0]["subject_id"], "product")
        self.assertEqual(regions[0]["frame_index"], 0)
        self.assertTrue(regions[0]["protected"])
        self.assertTrue(0.0 <= regions[0]["x1"] <= regions[0]["x2"] <= 1.0)

    def test_targeted_remote_edit_marks_locked_product_as_keep(self):
        class FakeFal:
            def upload_file(self, path): return f"uploaded:{path}"
            def subscribe(self, endpoint, arguments):
                self.endpoint, self.arguments = endpoint, arguments
                return {"video": {"url": "https://fal.example/edit.mp4"}}
        layer = SemanticLayer.from_rles("product", "product", ["0 1 3"], 2, 2, locked=True)
        masks = quad_masks_for_edit([layer], 1, (2, 2), whole_background=True)   # explicit (SEM-020)
        client = FakeFal()

        result = FalVoidVideoInpainter(client).edit("source.mp4", "edit-mask.mp4", "rainy street")

        self.assertEqual(masks[0][0, 0], 255)
        self.assertEqual(masks[0][1, 1], 0)
        self.assertEqual(client.arguments["quad_mask_video_url"], "uploaded:edit-mask.mp4")
        self.assertEqual(result["video"]["url"], "https://fal.example/edit.mp4")
    def test_preservation_gate_rejects_a_changed_locked_pixel(self):
        original = np.full((3, 3, 3), 20, dtype=np.uint8)
        candidate = original.copy()
        candidate[1, 1] = 99
        layer = SemanticLayer.from_rles("product", "product", ["4 1 4"], 3, 3, locked=True)

        metrics = preservation_metrics([original], [candidate], [layer])

        self.assertEqual(metrics.protected_pixels, 1)
        self.assertEqual(metrics.changed_protected_pixels, 1)
        with self.assertRaises(PreservationError):
            require_preservation(metrics)

    def test_preservation_gate_accepts_lossless_locked_pixels(self):
        original = np.full((3, 3, 3), 20, dtype=np.uint8)
        candidate = original.copy()
        candidate[0, 0] = 99
        layer = SemanticLayer.from_rles("product", "product", ["4 1 4"], 3, 3, locked=True)

        metrics = preservation_metrics([original], [candidate], [layer])

        require_preservation(metrics)

    def test_feathering_only_extends_outside_the_hard_protected_mask(self):
        mask = np.zeros((7, 7), dtype=bool)
        mask[3, 3] = True
        alpha = feather_outside_protection(mask, pixels=2)

        self.assertEqual(alpha[3, 3], 1.0)
        self.assertGreater(alpha[3, 4], 0.0)
        self.assertEqual(alpha[0, 0], 0.0)
    def test_fal_segmenter_uploads_immutable_source_and_builds_locked_layer(self):
        class FakeFal:
            def __init__(self):
                self.uploaded = []
                self.arguments = None

            def upload_file(self, path):
                self.uploaded.append(path)
                return "https://uploads.example/source.mp4"

            def subscribe(self, endpoint, arguments):
                self.arguments = (endpoint, arguments)
                return {"rle": ["1 2 1", "2 2"]}

        client = FakeFal()
        layer = FalSamVideoSegmenter(client).segment(
            "source.mp4", prompt="watch", tracking_id="watch-42", height=2, width=2,
        )

        self.assertEqual(client.uploaded, ["source.mp4"])
        self.assertEqual(client.arguments[0], "fal-ai/sam-3/video-rle")
        self.assertEqual(client.arguments[1]["video_url"], "https://uploads.example/source.mp4")
        self.assertEqual(client.arguments[1]["prompt"], "watch")
        self.assertFalse(client.arguments[1]["apply_mask"])
        self.assertEqual(layer.tracking_id, "watch-42")
        self.assertTrue(layer.locked)

    def test_fal_segmenter_supports_multiple_objects_with_one_source_upload(self):
        class FakeFal:
            def __init__(self): self.uploads = 0
            def upload_file(self, path): self.uploads += 1; return "https://uploads.example/source.mp4"
            def subscribe(self, endpoint, arguments): return {"rle": ["1 2 1"]}
        client = FakeFal()

        layers = FalSamVideoSegmenter(client).segment_many(
            "source.mp4", [("watch-1", "watch"), ("bottle-2", "bottle")], height=2, width=2,
        )

        self.assertEqual(client.uploads, 1)
        self.assertEqual([layer.tracking_id for layer in layers], ["watch-1", "bottle-2"])

    def test_fal_segmenter_accepts_rles_returned_as_a_json_file(self):
        class FakeFal:
            def upload_file(self, path): return "https://uploads.example/source.mp4"
            def subscribe(self, endpoint, arguments): return {"rle": {"url": "https://fal.example/masks.json"}}

        layer = FalSamVideoSegmenter(
            FakeFal(), download_text=lambda url: '["1 2 1", "2 2"]',
        ).segment("source.mp4", prompt="watch", tracking_id="watch-42", height=2, width=2)

        self.assertEqual(layer.masks.frame_count, 2)

    def test_locked_product_pixels_survive_background_replacement(self):
        original = np.zeros((4, 5, 3), dtype=np.uint8)
        original[:, :] = (12, 34, 56)
        background = np.zeros_like(original)
        background[:, :] = (200, 100, 50)
        mask = np.zeros((4, 5), dtype=bool)
        mask[1:3, 2:4] = True
        layer = SemanticLayer("product-1", "product", MaskSequence("product-1", [mask]), locked=True)

        edited = replace_background(original, background, [layer])

        self.assertTrue(np.array_equal(edited[mask], original[mask]))
        self.assertTrue(np.array_equal(edited[~mask], background[~mask]))
        self.assertTrue(np.array_equal(original, np.full_like(original, (12, 34, 56))))

    def test_rle_masks_keep_one_tracking_id_across_frames(self):
        layer = SemanticLayer.from_rles(
            tracking_id="watch-42",
            name="watch",
            frame_rles=["1 2 1", "2 2"],
            height=2,
            width=2,
            locked=True,
        )

        self.assertEqual(layer.tracking_id, "watch-42")
        self.assertEqual(layer.masks.frame_count, 2)
        self.assertEqual(layer.masks.frame(0).sum(), 2)
        self.assertEqual(layer.masks.frame(1).sum(), 2)

    def test_sam_empty_rle_frame_is_an_absent_object_not_an_invalid_mask(self):
        layer = SemanticLayer.from_rles("product", "product", ["", "0 4"], 2, 2, locked=True)

        self.assertEqual(layer.masks.frame_count, 2)
        self.assertEqual(layer.masks.frame(0).sum(), 0)
        self.assertEqual(layer.masks.frame(1).sum(), 4)

    def test_each_video_frame_uses_its_temporally_tracked_mask(self):
        original = [np.full((2, 2, 3), 10, dtype=np.uint8), np.full((2, 2, 3), 20, dtype=np.uint8)]
        background = [np.full((2, 2, 3), 100, dtype=np.uint8), np.full((2, 2, 3), 200, dtype=np.uint8)]
        layer = SemanticLayer.from_rles("bottle-7", "bottle", ["0 1 3", "3 1"], 2, 2, locked=True)

        rendered = replace_background_frames(original, background, [layer])

        self.assertEqual(rendered[0][0, 0, 0], 10)
        self.assertEqual(rendered[0][1, 1, 0], 100)
        self.assertEqual(rendered[1][1, 1, 0], 20)
        self.assertEqual(rendered[1][0, 0, 0], 200)

    def test_video_compositor_writes_a_new_video_and_keeps_locked_pixel(self):
        class Capture:
            def __init__(self, frames): self.frames, self.index, self.released = frames, 0, False
            def isOpened(self): return True
            def get(self, prop): return {1: 2, 2: 2, 3: 24}[prop]
            def read(self):
                if self.index == len(self.frames): return False, None
                frame = self.frames[self.index]; self.index += 1; return True, frame
            def release(self): self.released = True
        class Writer:
            def __init__(self): self.frames, self.released = [], False
            def write(self, frame): self.frames.append(frame)
            def release(self): self.released = True
        class FakeCV2:
            CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_PROP_FPS = 1, 2, 3
            def __init__(self): self.captures = [Capture([np.full((2, 2, 3), 10, np.uint8)]), Capture([np.full((2, 2, 3), 99, np.uint8)])]; self.writer = Writer()
            def VideoCapture(self, path): return self.captures.pop(0)
            def VideoWriter_fourcc(self, *code): return 0
            def VideoWriter(self, *args): return self.writer
        cv2 = FakeCV2()
        layer = SemanticLayer.from_rles("item", "item", ["0 1 3"], 2, 2, locked=True)

        composite_video("original.mp4", "background.mp4", "render.mp4", [layer], cv2_module=cv2)

        self.assertEqual(cv2.writer.frames[0][0, 0, 0], 10)
        self.assertEqual(cv2.writer.frames[0][1, 1, 0], 99)
        self.assertTrue(cv2.writer.released)
