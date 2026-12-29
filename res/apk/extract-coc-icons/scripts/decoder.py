"""Read CoC SC6 UI/asset exports and decode embedded or standalone SCTX ASTC textures."""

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

ASTC_BLOCKS = {
    204: (4, 4),
    205: (5, 4),
    206: (5, 5),
    207: (6, 5),
    208: (6, 6),
    209: (8, 5),
    210: (8, 6),
    211: (8, 8),
    212: (10, 5),
    213: (10, 6),
    214: (10, 8),
    215: (10, 10),
    216: (12, 10),
    217: (12, 12),
}


def uint(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def _fb_fields(buf, obj):
    vtable = obj - struct.unpack_from("<i", buf, obj)[0]
    vt_len = struct.unpack_from("<H", buf, vtable)[0]
    return [
        obj + struct.unpack_from("<H", buf, p)[0] if struct.unpack_from("<H", buf, p)[0] else 0
        for p in range(vtable + 4, vtable + vt_len, 2)
    ]


def decode_sctx(data, label="sctx"):
    """Decode an SCTX texture (ASTC 4x4/6x6/..., raw 16-byte-aligned or Zstd-compressed) to BGRA array."""
    if len(data) < 16 or data[8:12] != b"SCTX":
        raise ValueError(f"Unsupported SCTX header for {label}")
    h0 = uint(data, 0)
    hdr = data[4 : 4 + h0]
    fields = _fb_fields(hdr, uint(hdr, 0))
    if len(fields) < 8 or not (fields[1] and fields[2] and fields[3] and fields[7]):
        raise ValueError(f"Incomplete SCTX metadata for {label}")
    fmt = struct.unpack_from("<I", hdr, fields[1])[0]
    width = struct.unpack_from("<H", hdr, fields[2])[0]
    height = struct.unpack_from("<H", hdr, fields[3])[0]
    data_len = struct.unpack_from("<I", hdr, fields[7])[0]
    if fmt not in ASTC_BLOCKS or not 0 < width * height <= 4096**2:
        raise ValueError(f"Unsupported SCTX format for {label} ({width}x{height}, format {fmt})")
    bw, bh = ASTC_BLOCKS[fmt]
    expected = ((width + bw - 1) // bw) * ((height + bh - 1) // bh) * 16
    if data_len < expected:
        raise ValueError(f"Unexpected SCTX payload length for {label}: {data_len} < {expected}")

    pos = 4 + h0
    h1 = uint(data, pos)
    payload_pos = pos + 4 + h1
    payload = data[payload_pos:]
    if payload[:4] == b"\x28\xb5\x2f\xfd":
        raw = zstandard.ZstdDecompressor().decompress(payload, max_output_size=64 * 1024**2)
    else:
        aligned = (payload_pos + 15) & ~15
        raw = data[aligned:]
        if len(raw) < expected:
            raw = payload
    if len(raw) < expected:
        raise ValueError(f"Truncated SCTX payload for {label}: {len(raw)} < {expected}")
    pixels = texture2ddecoder.decode_astc(raw[:expected], width, height, bw, bh)
    return np.frombuffer(pixels, np.uint8).reshape(height, width, 4)


def sctx_to_image(data, label="sctx"):
    """Decode a standalone SCTX file into a straight-RGBA Pillow image."""
    bgra = decode_sctx(data, label=label)
    arr = bgra.astype(np.float32) / 255.0
    alpha = arr[:, :, 3:4]
    # Unpremultiply only when RGB does not already exceed alpha (standalone textures can be premultiplied).
    if np.all(arr[:, :, :3] <= alpha + 2 / 255):
        arr[:, :, :3] /= np.maximum(alpha, 1 / 255)
    pixels = np.clip(np.rint(arr * 255), 0, 255).astype(np.uint8)
    return Image.fromarray(cv2.cvtColor(pixels, cv2.COLOR_BGRA2RGBA))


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


class SCPackage:
    """Decode one SC6 package (e.g. sc/ui.sc, ui/sc/icons.sc) and its sibling SCTX atlases."""

    def __init__(self, archive, sc_path):
        self.archive = archive
        self.apk = archive.apk
        self.sc_path = sc_path
        self.stem = sc_path.removesuffix(".sc")
        sc = archive.attachment(sc_path)
        start = 12 + uint(sc, 8)
        if sc[:6] != b"SC\x06\0\0\0" or sc[start : start + 4] != b"\x28\xb5\x2f\xfd":
            raise ValueError(f"Expected SC6 with a Zstandard payload in {sc_path}")
        self.data = zstandard.ZstdDecompressor().decompress(sc[start:], max_output_size=200_000_000)
        self.read_tables()

    # SC6 stores a sequence of size-prefixed FlatBuffers. Pointers are relative
    # to the field itself. A missing vtable slot denotes the default value.
    def u16(self, offset):
        return struct.unpack_from("<H", self.data, offset)[0]

    def u32(self, offset):
        return uint(self.data, offset)

    def ptr(self, offset):
        return offset + self.u32(offset) if offset else 0

    def fields(self, obj):
        return _fb_fields(self.data, obj)

    def vector(self, offset):
        return [self.ptr(offset + 4 + 4 * i) for i in range(self.u32(offset))]

    def read_tables(self):
        roots = []
        pos = 0
        while pos < len(self.data):
            roots.append(self.ptr(pos + 4))
            pos += 4 + self.u32(pos)
        if len(roots) < 7 or pos != len(self.data):
            raise ValueError(f"Unsupported SC6 chunk layout in {self.sc_path}")
        base = list(map(self.ptr, self.fields(roots[0])))
        self.strings = [
            self.data[p + 4 : p + 4 + self.u32(p)].decode(errors="replace")
            for p in self.vector(base[0])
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

    @lru_cache(maxsize=16)
    def atlas(self, index):
        path = f"{self.stem}_{index}.sctx"
        return decode_sctx(self.archive.attachment(path), label=path)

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

    def render(self, export, rank=None, tier=None, min_size=30, trim=False):
        layers = list(self.layers(self.exports[export], np.eye(3), tier))
        if not layers:
            raise ValueError(f"No shapes in {self.sc_path}:{export}")
        _, xy, uv, _, _ = max(layers, key=lambda l: np.prod(np.ptp(l[1], axis=0)))
        xy_area = np.prod(np.ptp(xy, axis=0))
        ratio = np.prod(np.ptp(uv, axis=0)) / xy_area if xy_area > 0 else 1.0
        scale = max(1, min(2, round(np.sqrt(ratio))))
        points = np.vstack([layer[1] for layer in layers])
        origin = points.min(axis=0)
        width, height = map(int, np.ceil(np.ptp(points, axis=0) * scale))
        if min(width, height) < min_size or width * height > 4_000_000:
            raise ValueError(f"Unexpected size for {self.sc_path}:{export}: {width}x{height}")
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
            if nested and isinstance(rank, int):
                # Player league tiers: badge is a nested clip, shield is a direct child.
                plate = np.vstack(nested)
                center = ((plate.min(0) + plate.max(0)) / 2 - origin) * scale
                font = ImageFont.truetype(io.BytesIO(font_data), 26 * scale)
                left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
                stroke_width = round(1.3 * scale)
            else:
                # Builder Base, Capital and Legacy leagues fit the label inside the dark badge plate.
                plate = np.vstack(nested) if nested else layers[-1][1]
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
        bbox = image.getbbox()
        if not bbox:
            raise ValueError(f"Empty export {self.sc_path}:{export}")
        if trim:
            image = image.crop(bbox)
        return image


class UI:
    """APK asset reader with cached SC6 packages, logic CSV tables and localization lookups."""

    def __init__(self, apk):
        self.apk = apk
        self.attachments = {}
        for name in apk.namelist():
            if not name.endswith(".scattachment"):
                continue
            with apk.open(name) as f:
                header = f.read(256)
            length = uint(header, 8)
            path = header[12 : 12 + length].decode(errors="replace").removeprefix("source_assets:/")
            if path.endswith((".sc", ".sctx")):
                self.attachments[path] = (name, uint(header, 4))
        self._packages = {}
        self.main = self.package("sc/ui.sc")
        self.exports = self.main.exports

    def attachment(self, path):
        name, offset = self.attachments[path]
        return self.apk.read(name)[offset:]

    def package(self, sc_path):
        pkg = self._packages.get(sc_path)
        if pkg is None:
            pkg = SCPackage(self, sc_path)
            self._packages[sc_path] = pkg
        return pkg

    @lru_cache(None)
    def table(self, name):
        reader = csv.DictReader(csv_stream(self.apk.read(f"assets/logic/{name}.csv")))
        next(reader)  # column types
        return [row for row in reader if row["Name"]]

    def locale(self, lang):
        rows = csv.reader(csv_stream(self.apk.read(f"assets/localization/{lang}.csv")))
        return {row[0]: row[1] for row in rows if len(row) > 1}

    def badge_tid(self, export, sc_path="sc/ui.sc"):
        return self.package(sc_path).badge_tid(export)

    def render(self, export, rank=None, tier=None, sc_path="sc/ui.sc", min_size=30, trim=False):
        return self.package(sc_path).render(export, rank=rank, tier=tier, min_size=min_size, trim=trim)

    def render_sctx(self, asset_path):
        return sctx_to_image(self.apk.read(asset_path), label=asset_path)
