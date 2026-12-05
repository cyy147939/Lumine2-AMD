"""Read selected rows from the installed GGUF and write an independent output-head LoRA."""
import array
import ctypes as ct
import os
import struct
import sys


SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


def integer(stream, fmt):
    return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))[0]


def string(stream):
    return stream.read(integer(stream, "<Q")).decode("utf-8")


def skip_values(stream, kind, count):
    if kind == 8:
        for _ in range(count):
            stream.seek(integer(stream, "<Q"), 1)
    elif kind == 9:
        for _ in range(count):
            item = integer(stream, "<I")
            skip_values(stream, item, integer(stream, "<Q"))
    else:
        stream.seek(SIZES[kind] * count, 1)


def output_meta(path):
    with path.open("rb") as stream:
        if stream.read(8) != b"GGUF\x03\0\0\0":
            raise ValueError("Expected a little-endian GGUF v3 model")
        tensors, metadata = struct.unpack("<QQ", stream.read(16))
        alignment = 32
        architecture = None
        for _ in range(metadata):
            name, kind = string(stream), integer(stream, "<I")
            if name == "general.architecture" and kind == 8:
                architecture = string(stream)
            elif name == "general.alignment" and kind == 4:
                alignment = integer(stream, "<I")
            else:
                skip_values(stream, kind, 1)
        head = None
        for _ in range(tensors):
            name, count = string(stream), integer(stream, "<I")
            shape = struct.unpack("<" + "Q" * count, stream.read(8 * count))
            kind, offset = struct.unpack("<IQ", stream.read(12))
            if name == "output.weight":
                head = shape, kind, offset
        if architecture != "qwen35" or head is None:
            raise ValueError("Expected a Qwen3.5 GGUF with an independent output.weight")
        data = (stream.tell() + alignment - 1) // alignment * alignment
        return architecture, head[0], head[1], data + head[2]


class TypeTraits(ct.Structure):
    _fields_ = [("name", ct.c_char_p), ("block", ct.c_int64), ("interleave", ct.c_int64),
                ("size", ct.c_size_t), ("quantized", ct.c_bool),
                ("to_float", ct.c_void_p), ("from_float", ct.c_void_p)]


def load_rows(model, runtime, token_ids):
    arch, (width, vocabulary), kind, offset = output_meta(model)
    if not all(0 <= token < vocabulary for token in token_ids):
        raise ValueError("Token ID outside the base model vocabulary")
    with os.add_dll_directory(str(runtime)):
        lib = ct.CDLL(str(runtime / "ggml-base.dll"))
        lib.ggml_get_type_traits.restype = ct.POINTER(TypeTraits)
        lib.ggml_get_type_traits.argtypes = [ct.c_int]
        trait = lib.ggml_get_type_traits(kind).contents
        if not trait.to_float or width % trait.block:
            raise ValueError("Unsupported GGUF output weight encoding")
        unpack = ct.CFUNCTYPE(None, ct.c_void_p, ct.POINTER(ct.c_float), ct.c_int64)(trait.to_float)
        size = width // trait.block * trait.size
        rows = []
        with model.open("rb") as stream:
            for token in token_ids:
                stream.seek(offset + token * size)
                raw = stream.read(size)
                if len(raw) != size:
                    raise EOFError("Truncated output weight row")
                floats = (ct.c_float * width)()
                unpack(raw, floats, width)
                rows.append(list(floats))
    return arch, vocabulary, rows


def packed_text(text):
    raw = text.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def write_adapter(path, arch, vocabulary, token_ids, basis, coefficients):
    if sys.byteorder != "little":
        raise ValueError("This local GGUF writer requires a little-endian host")
    rank, width = len(basis), len(basis[0])
    a = array.array("f", (x for row in basis for x in row))
    b = array.array("f", [0.0]) * (vocabulary * rank)
    for token, row in zip(token_ids, coefficients, strict=True):
        if len(row) != rank:
            raise ValueError("Incorrect adapter coefficient shape")
        b[token * rank:(token + 1) * rank] = array.array("f", row)
    metadata = {"general.type": "adapter", "general.architecture": arch, "general.name": "Lumine2 game actions",
                "adapter.type": "lora", "adapter.lora.alpha": float(rank)}
    header = bytearray(struct.pack("<4sIQQ", b"GGUF", 3, 2, len(metadata)))
    for name, value in metadata.items():
        header.extend(packed_text(name))
        header.extend(struct.pack("<If", 6, value) if isinstance(value, float)
                      else struct.pack("<I", 8) + packed_text(value))
    a_bytes = len(a) * a.itemsize
    pad = -a_bytes % 32
    for name, dims, offset in [("output.weight.lora_a", (width, rank), 0),
                               ("output.weight.lora_b", (rank, vocabulary), a_bytes + pad)]:
        header.extend(packed_text(name) + struct.pack("<IQQIQ", 2, *dims, 0, offset))
    header.extend(bytes(-len(header) % 32))
    temporary = path.with_suffix(".partial")
    with temporary.open("wb") as output:
        output.write(header)
        a.tofile(output)
        output.write(bytes(pad))
        b.tofile(output)
    temporary.replace(path)
