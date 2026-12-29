"""Read CoC SC6 UI exports and decode embedded SCTX ASTC 4x4 textures."""

import csv
import io
import lzma
import struct
from functools import lru_cache

import cv2
import numpy as np
import texture2ddecoder
import zstandard
from PIL import Image, ImageDraw, ImageFont


def uint(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def csv_stream(data):
    # Logic tables have a signature prefix. The LZMA size field is only 4 bytes.
    if data.startswith(b"Sig:"):
        data = data[68:]
    size = uint(data, 5)
    if size > 64 * 1024**2:
        raise ValueError("Unexpected CSV size")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=128 * 1024**2)
    raw = decoder.decompress(data[:9] + bytes(4) + data[9:], max_length=size + 1)
    if len(raw) != size:
        raise ValueError("Truncated CSV")
    return io.StringIO(raw.decode("utf-8-sig"), newline="")


class UI:
    def __init__(self, apk):
        self.apk = apk
        self.attachments = {}
        for name in apk.namelist():
            if not name.endswith(".scattachment"):
                continue
            with apk.open(name) as f:
                header = f.read(256)
            length = uint(header, 8)
            path = header[12 : 12 + length].decode().removeprefix("source_assets:/")
            if path == "sc/ui.sc" or path.startswith("sc/ui_") and path.endswith(".sctx"):
                self.attachments[path] = (name, uint(header, 4))

        sc = self.attachment("sc/ui.sc")
        start = 12 + uint(sc, 8)
        if sc[:6] != b"SC\x06\0\0\0" or sc[start : start + 4] != b"\x28\xb5\x2f\xfd":
            raise ValueError("Expected SC6 with a Zstandard payload in sc/ui.sc")
        self.data = zstandard.ZstdDecompressor().decompress(sc[start:], max_output_size=200_000_000)
        self.read_tables()

    def attachment(self, path):
        name, offset = self.attachments[path]
        return self.apk.read(name)[offset:]

    @lru_cache(None)
    def table(self, name):
        reader = csv.DictReader(csv_stream(self.apk.read(f"assets/logic/{name}.csv")))
        next(reader)  # column types
        return [row for row in reader if row["Name"]]

    def locale(self, lang):
        rows = csv.reader(csv_stream(self.apk.read(f"assets/localization/{lang}.csv")))
        return {row[0]: row[1] for row in rows if len(row) > 1}

    # SC6 stores a sequence of size-prefixed FlatBuffers. Pointers are relative
    # to the field itself. A missing vtable slot denotes the default value.
    def u16(self, offset):
        return struct.unpack_from("<H", self.data, offset)[0]

    def u32(self, offset):
        return uint(self.data, offset)

    def ptr(self, offset):
        return offset + self.u32(offset) if offset else 0

    def fields(self, obj):
        vtable = obj - struct.unpack_from("<i", self.data, obj)[0]
        return [
            obj + self.u16(p) if self.u16(p) else 0
            for p in range(vtable + 4, vtable + self.u16(vtable), 2)
        ]

    def vector(self, offset):
        return [self.ptr(offset + 4 + 4 * i) for i in range(self.u32(offset))]

    def read_tables(self):
        roots = []
        pos = 0
        while pos < len(self.data):
            roots.append(self.ptr(pos + 4))
            pos += 4 + self.u32(pos)
        if len(roots) < 7 or pos != len(self.data):
            raise ValueError("Unsupported SC6 chunk layout")
        base = list(map(self.ptr, self.fields(roots[0])))
        self.strings = [
            self.data[p + 4 : p + 4 + self.u32(p)].decode() for p in self.vector(base[0])
        ]
        self.timeline, self.vertices = base[4:6]
        self.banks = [tuple(map(self.ptr, self.fields(p))) for p in self.vector(base[6])]
        ids, names = map(self.ptr, self.fields(roots[1]))
        self.exports = {
            self.strings[self.u32(names + 4 + 4 * i)]: self.u16(ids + 4 + 2 * i)
            for i in range(self.u32(ids))
        }
        self.shapes, self.movies = {}, {}
        for chunk, target in [(roots[3], self.shapes), (roots[4], self.movies)]:
            for obj in self.vector(self.ptr(self.fields(chunk)[0])):
                fields = self.fields(obj)
                key = self.u16(fields[0]) if fields[0] else 0
                target[key] = fields + [0] * max(0, 11 - len(fields))

    def children(self, movie, tier):
        nodes, frames = self.ptr(movie[5]), self.ptr(movie[8])
        if not nodes or not frames:
            return
        # Resolve frame names instead of relying on build-specific object IDs.
        labels = {self.strings[self.u32(frames + 8 + 8 * j)]: j for j in range(self.u32(frames))}
        if "wl_tier_1" in labels:
            if not tier:
                return
            frame = labels[f"wl_tier_{tier}"]
        else:
            frame = labels.get("idle", 0)
        start = self.timeline + 4 + 2 * (self.u32(movie[9]) if movie[9] else 0)
        start += 6 * sum(self.u32(frames + 4 + 8 * j) for j in range(frame))
        for j in range(self.u32(frames + 4 + 8 * frame)):
            index, transform, color = struct.unpack_from("<3H", self.data, start + 6 * j)
            yield self.u16(nodes + 4 + 2 * index), transform, color

    @lru_cache(maxsize=8)
    def atlas(self, index):
        data = self.attachment(f"sc/ui_{index}.sctx")
        fmt, width, height = struct.unpack_from("<IHH", data, 40)
        if (
            data[8:12] != b"SCTX"
            or fmt != 204
            or width % 4
            or height % 4
            or not 0 < width * height <= 4096**2
            or len(data) != width * height + 112
        ):
            raise ValueError(
                f"Unsupported SCTX layout for atlas {index} ({width}x{height}, format {fmt})"
            )
        pixels = texture2ddecoder.decode_astc(data[112:], width, height, 4, 4)
        return np.frombuffer(pixels, np.uint8).reshape(height, width, 4)

    def layers(self, obj, transform, tier, opacity=1.0, depth=0):
        if depth > 48:
            raise ValueError("Unexpected movie clip recursion")
        if obj in self.shapes:
            commands = self.ptr(self.shapes[obj][1])
            for i in range(self.u32(commands)):
                _, tex, count, first = struct.unpack_from("<4I", self.data, commands + 4 + 16 * i)
                points = np.array(
                    [
                        struct.unpack_from("<ffHH", self.data, self.vertices + 4 + 12 * (first + j))
                        for j in range(count)
                    ]
                )
                xy = points[:, :2] @ transform[:2, :2].T + transform[:2, 2]
                height, width = self.atlas(tex).shape[:2]
                uv = np.rint(points[:, 2:] * [width, height] / 65535)
                yield tex, xy, uv, opacity, depth
        elif obj in self.movies:
            movie = self.movies[obj]
            matrices, colors = self.banks[self.data[movie[10]] if movie[10] else 0]
            for child, matrix, color in self.children(movie, tier):
                alpha = 1 if color == 65535 else self.data[colors + 4 + 7 * color + 3] / 255
                if opacity * alpha <= 0.02:
                    continue
                child_transform = transform
                if matrix != 65535:
                    a, b, c, d, x, y = struct.unpack_from(
                        "<6f", self.data, matrices + 4 + 24 * matrix
                    )
                    child_transform = transform @ np.array([[a, c, x], [b, d, y], [0, 0, 1]])
                yield from self.layers(child, child_transform, tier, opacity * alpha, depth + 1)

    def badge_tid(self, export):
        movie = self.movies.get(self.exports.get(export))
        if not movie or not movie[6]:
            return None
        names_p = self.ptr(movie[6])
        for i in range(self.u32(names_p)):
            name = self.strings[self.u32(names_p + 4 + 4 * i)]
            if name.startswith("TID_LEAGUE_"):
                return name
        return None

    def render(self, export, rank=None, tier=None):
        layers = list(self.layers(self.exports[export], np.eye(3), tier))
        if not layers:
            raise ValueError(f"No shapes in {export}")
        _, xy, uv, _, _ = max(layers, key=lambda l: np.prod(np.ptp(l[1], axis=0)))
        ratio = np.prod(np.ptp(uv, axis=0)) / np.prod(np.ptp(xy, axis=0))
        scale = max(1, min(2, round(np.sqrt(ratio))))
        points = np.vstack([layer[1] for layer in layers])
        origin = points.min(axis=0)
        width, height = map(int, np.ceil(np.ptp(points, axis=0) * scale))
        if min(width, height) < 30 or width * height > 4_000_000:
            raise ValueError(f"Unexpected size for {export}: {width}x{height}")
        result = np.zeros((height, width, 4), np.float32)
        for tex, xy, uv, opacity, _ in layers:
            xy = (xy - origin) * scale
            if len(xy) < 3 or min(np.ptp(xy, axis=0)) < 0.1:
                continue
            # Map pixel centers back to atlas UVs, including rotated and mirrored sprites.
            affine = np.linalg.lstsq(np.c_[xy, np.ones(len(xy))], uv, rcond=None)[0].T
            affine[:, 2] += affine[:, :2] @ [0.5, 0.5] - 0.5
            src = (
                cv2.warpAffine(
                    self.atlas(tex),
                    affine,
                    (width, height),
                    flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                ).astype(np.float32)
                / 255
            )
            mask = np.zeros((height, width), np.uint8)
            hull = cv2.convexHull(np.rint((xy - 0.5) * 256).astype("int32"))
            cv2.fillConvexPoly(mask, hull, 255, shift=8)
            src *= mask[:, :, None] * (opacity / 255)
            result = src + result * (1 - src[:, :, 3:4])
        # ASTC output uses premultiplied BGRA. PNG needs straight RGBA.
        result[:, :, :3] /= np.maximum(result[:, :, 3:4], 1 / 255)
        pixels = np.clip(np.rint(result * 255), 0, 255).astype("uint8")
        image = Image.fromarray(cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGBA))
        if rank:
            nested = [xy for _, xy, _, _, depth in layers if depth > 1]
            draw = ImageDraw.Draw(image)
            text = str(rank)
            font_data = self.apk.read("assets/font/Supercell-Magic_5.ttf")
            if nested:
                # The badge is a nested clip, the shield itself is a direct child.
                plate = np.vstack(nested)
                center = ((plate.min(0) + plate.max(0)) / 2 - origin) * scale
                font = ImageFont.truetype(io.BytesIO(font_data), 26 * scale)
                left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
                stroke_width = round(1.3 * scale)
            else:
                # Builder Base and Capital leagues place the dark badge plate as the final top-level shape.
                plate = layers[-1][1]
                plate_px = np.ptp(plate, axis=0) * scale
                center = ((plate.min(0) + plate.max(0)) / 2 - origin) * scale
                size = max(10, round(plate_px[1] * 0.54))
                while size > 8:
                    font = ImageFont.truetype(io.BytesIO(font_data), size)
                    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
                    if (right - left) <= plate_px[0] * 0.72 and (bottom - top) <= plate_px[1] * 0.62:
                        break
                    size -= 1
                stroke_width = max(1, round(size * 0.08))
            draw.text(
                (center[0] - (left + right) / 2, center[1] - (top + bottom) / 2),
                text,
                font=font,
                fill="white",
                stroke_width=stroke_width,
                stroke_fill="black",
            )
        if not image.getbbox():
            raise ValueError(f"Empty export {export}")
        return image
