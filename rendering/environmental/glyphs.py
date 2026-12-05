"""SynthTiger adaptations, copyright NAVER Corp. See LICENSE-SynthTiger.txt."""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


class TextLayer:
    """The upstream horizontal TextLayer draw path, with precise Pillow bounds."""
    def __init__(self, text, path, size, color, plane, align, margin=4):
        font = ImageFont.truetype(str(path), size=size)
        image = Image.new("RGBA", plane)
        draw = ImageDraw.Draw(image)
        bounds = draw.multiline_textbbox((0, 0), text, font=font, align=align)
        width, height = bounds[2]-bounds[0], bounds[3]-bounds[1]
        if width <= 0 or height <= 0 or width > plane[0]-2*margin or height > plane[1]-2*margin:
            raise ValueError("Exact environmental text does not fit its surface")
        x = {"left": margin, "center": (plane[0]-width)/2, "right": plane[0]-width-margin}[align]
        draw.multiline_text((x-bounds[0], (plane[1]-height)/2-bounds[1]), text,
                            font=font, fill=(*color[::-1], 255), align=align)
        self.image = np.asarray(image).copy()


def blend_image(src, dst, mode="normal"):
    """Alpha compositing against opaque video, with explicit material blend modes."""
    alpha = src[..., 3:4].astype(np.float32) / 255
    ink = src[..., :3].astype(np.float32)
    if mode == "multiply":
        ink *= dst / 255
    return np.rint(ink * alpha + dst * (1-alpha)).clip(0, 255).astype(np.uint8)


class BaseTexture:
    """Use the selected surface itself as the texture, with explicit transfer strength."""
    @staticmethod
    def apply(warped, surface, strength, distress):
        luminance = cv2.cvtColor(surface, cv2.COLOR_BGR2GRAY).astype(np.float32)
        grain = luminance - cv2.GaussianBlur(luminance, (0, 0), 3)
        warped[..., :3] = np.clip(warped[..., :3].astype(np.float32) + grain[..., None]*strength, 0, 255)
        warped[..., 3] = np.rint(warped[..., 3] * (1-distress*np.clip(-grain/18, 0, 1)))


class TextBorder:
    @staticmethod
    def apply(image, size):
        border = image.copy()
        border[..., :3] = 0
        border[..., 3] = cv2.dilate(image[..., 3], np.ones((2*size+1, 2*size+1), np.uint8))
        return _over(image, border)


class TextShadow:
    @staticmethod
    def apply(image, offset):
        shadow = np.zeros_like(image)
        shadow[offset:, offset:, 3] = image[:-offset, :-offset, 3] // 2
        return _over(image, shadow)


def _over(src, dst):
    return np.asarray(Image.alpha_composite(Image.fromarray(dst), Image.fromarray(src))).copy()


def paste_image(src, dst, transform, mode, texture, distress, opacity):
    """Warp premultiplied glyphs to the surface before applying the material blend."""
    height, width = dst.shape[:2]
    premultiplied = src.astype(np.float32)
    premultiplied[..., :3] *= premultiplied[..., 3:4] / 255
    warped = cv2.warpPerspective(premultiplied, transform, (width, height))
    alpha = warped[..., 3:4]
    np.divide(warped[..., :3]*255, alpha, out=warped[..., :3], where=alpha>0)
    warped = np.rint(warped).clip(0, 255).astype(np.uint8)
    warped[..., 3] = np.rint(warped[..., 3] * opacity)
    BaseTexture.apply(warped, dst, texture, distress)
    return blend_image(warped, dst, mode)
