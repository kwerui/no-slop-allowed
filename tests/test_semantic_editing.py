import unittest

import numpy as np

from semantic.compositor import replace_background, replace_background_frames
from semantic.video_io import composite_video
from semantic.fal_sam import FalSamVideoSegmenter
from semantic.models import MaskSequence, SemanticLayer


class SemanticEditingTests(unittest.TestCase):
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
