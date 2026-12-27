"""Guess a product's main colour from its shop photo, as one of the names the site can draw.

Needs Pillow. Only used for products the daily update has just found.
"""
import colorsys
import io
import re

from PIL import Image, ImageChops

NAMES = ("white", "offwhite", "champagne", "brown", "silver", "black", "navy", "red")


def shade(rgb):
    r, g, b = (c / 255 for c in rgb)
    hue, light, _ = colorsys.rgb_to_hls(r, g, b)
    hue, strength = hue * 360, max(r, g, b) - min(r, g, b)
    warm, blue, red = 15 <= hue < 60, 190 < hue < 270, hue < 15 or hue > 340
    if light < 0.2:
        return "navy" if strength > 0.09 and blue else "red" if strength > 0.2 and red else "black"
    if strength > 0.13:
        if blue and light < 0.55:
            return "navy"
        if red and light < 0.65:
            return "red"
    if warm and strength > 0.07 and light <= 0.8:
        return "champagne" if light > 0.5 else "brown"
    return "white" if light > 0.79 else "silver" if light > 0.42 else "black"


def from_photo(data, category):
    photo = Image.open(io.BytesIO(data)).convert("RGBA")
    im = Image.new("RGBA", photo.size, "white")
    im.alpha_composite(photo)
    im = im.convert("RGB")
    im.thumbnail((240, 240))
    plain = Image.new("RGB", im.size, im.getpixel((1, 1)))
    box = ImageChops.difference(im, plain).convert("L").point(lambda v: 255 * (v > 18)).getbbox()
    im = im.crop(box) if box else im
    if category.startswith("ac") and im.height > im.width * 0.7:
        im = im.crop((0, 0, im.width, int(im.height * 0.4)))  # the outdoor unit is shown underneath

    def pixels(left, top, right, bottom):
        part = im.crop((int(im.width * left), int(im.height * top), int(im.width * right), int(im.height * bottom)))
        raw = part.tobytes()
        return list(zip(raw[::3], raw[1::3], raw[2::3]))

    if category == "fan":  # thin blades, so count wood and metal tones instead of taking the middle
        inside = pixels(0.1, 0.25, 0.9, 0.85)
        tones = [shade(p) for p in inside if max(p) - min(p) < 100]
        for name in ("brown", "champagne"):
            if tones.count(name) > 0.05 * len(inside):
                return name
        return "white"
    middle = pixels(0.2, 0.12, 0.8, 0.88) if category == "fridge" else pixels(0.2, 0.2, 0.8, 0.6)
    name = shade([sorted(p[i] for p in middle)[len(middle) // 2] for i in range(3)])
    if category == "fridge":  # a white middle is usually the inside, with the door open
        return "silver" if name == "white" else name
    return "white" if name == "champagne" else name  # warm room light


def from_text(text):
    """The colour a shop states, when it states only one."""
    m = re.search(r"\bColou?r\s*:\s*((?:off.?)?[a-z]+)(?!\s*,)\b", text, re.I)
    if not m or re.match(r"\s*,", text[m.end():]):
        return None
    word = re.sub(r"\W", "", m.group(1).lower())
    word = {"ivory": "offwhite", "cream": "offwhite", "golden": "champagne", "gold": "champagne",
            "blue": "navy", "grey": "silver", "gray": "silver"}.get(word, word)
    return word if word in NAMES else None
