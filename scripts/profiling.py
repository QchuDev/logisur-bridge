"""Profiling del export de remitos de LogiSur. Solo lectura, solo stdlib.

Uso: python3 profiling.py [ruta_al_json]
"""
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT_PATH = (
    Path(__file__).resolve().parent.parent
    / "docs" / "consigna" / "caso-expreso-kit" / "remitos_2026-09-30.json"
)

# Misma lista que expreso_api.py (GET /v1/provinces)
# >> podría pegarle directo al enpoint
PROVINCES = [
    "Buenos Aires", "Ciudad Autónoma de Buenos Aires", "Catamarca", "Chaco", "Chubut",
    "Córdoba", "Corrientes", "Entre Ríos", "Formosa", "Jujuy", "La Pampa", "La Rioja",
    "Mendoza", "Misiones", "Neuquén", "Río Negro", "Salta", "San Juan", "San Luis",
    "Santa Cruz", "Santa Fe", "Santiago del Estero", "Tierra del Fuego", "Tucumán",
]

TOP_FIELDS = [
    "nro_remito", "fecha_remito", "cliente", "destinatario", "bultos", "peso_kg",
    "volumen_m3", "valor_declarado", "transportista", "servicio", "observaciones",
]
DEST_FIELDS = [
    "razon_social", "direccion", "localidad", "provincia", "codigo_postal", "telefono",
]
REQUIRED_STR = ["razon_social", "direccion", "localidad", "provincia", "codigo_postal"]


def section(title):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def norm(s):
    return re.sub(r"\s+", " ", strip_accents(str(s)).strip().lower())


def type_name(v):
    return type(v).__name__


def show_counter(counter, limit=None):
    for value, n in counter.most_common(limit):
        print(f"  {n:>4}  {value!r}")


def parse_number(v):
    """Devuelve (float|None, motivo). Acepta '145,1' y '1.234,5'."""
    if isinstance(v, bool):
        return None, "bool"
    if isinstance(v, (int, float)):
        return float(v), None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None, "string vacío"
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        try:
            return float(s), "string numérico"
        except ValueError:
            return None, "no numérico"
    return None, f"tipo {type_name(v)}"


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PATH
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    section(f"GENERAL · {path.name}")
    print(f"Registros: {len(data)}")
    non_dict = [r for r in data if not isinstance(r, dict)]
    print(f"Registros que no son objeto: {len(non_dict)}")
    data = [r for r in data if isinstance(r, dict)]

    section("ESTRUCTURA · claves presentes y tipos por campo")
    keys = Counter(k for r in data for k in r)
    for k, n in keys.most_common():
        types = Counter(type_name(r[k]) for r in data if k in r)
        flag = "" if n == len(data) else f"  <-- falta en {len(data) - n}"
        print(f"  {k:<18} {n:>4}  {dict(types)}{flag}")
    unexpected = set(keys) - set(TOP_FIELDS)
    if unexpected:
        print(f"Claves no esperadas: {sorted(unexpected)}")

    dests = [r["destinatario"] for r in data if isinstance(r.get("destinatario"), dict)]
    print(f"\nDestinatario como objeto: {len(dests)}/{len(data)}")
    for k in DEST_FIELDS:
        types = Counter(type_name(d.get(k)) for d in dests)
        print(f"  {k:<14} {dict(types)}")

    section("TRANSPORTISTA · valores distintos")
    show_counter(Counter(r.get("transportista") for r in data))
    groups = defaultdict(set)
    for r in data:
        t = r.get("transportista")
        if isinstance(t, str):
            groups[norm(t)].add(t)
    variants = {k: v for k, v in groups.items() if len(v) > 1}
    if variants:
        print("\nVariantes que normalizan al mismo valor:")
        for k, v in variants.items():
            print(f"  {k!r}: {sorted(v)}")

    section("SERVICIO · valores distintos")
    show_counter(Counter(r.get("servicio") for r in data))

    section("FECHA_REMITO · valores distintos")
    show_counter(Counter(r.get("fecha_remito") for r in data))

    section("CLIENTE · valores distintos")
    show_counter(Counter(r.get("cliente") for r in data))

    section("PROVINCIA · exacta vs API")
    prov = Counter(d.get("provincia") for d in dests)
    valid = set(PROVINCES)
    by_norm = {norm(p): p for p in PROVINCES}
    for value, n in prov.most_common():
        if value in valid:
            status = "OK"
        elif isinstance(value, str) and norm(value) in by_norm:
            status = f"normalizable -> {by_norm[norm(value)]!r}"
        else:
            status = "NO RECONOCIDA"
        print(f"  {n:>4}  {value!r:<40} {status}")

    section("NÚMEROS · bultos, peso_kg, volumen_m3, valor_declarado")
    for field in ["bultos", "peso_kg", "volumen_m3", "valor_declarado"]:
        issues = Counter()
        examples = defaultdict(list)
        for r in data:
            v = r.get(field)
            if v is None:
                issues["null/ausente"] += 1
                examples["null/ausente"].append(r.get("nro_remito"))
                continue
            num, why = parse_number(v)
            if why and why != "string numérico":
                issues[why] += 1
                examples[why].append((r.get("nro_remito"), v))
            elif why == "string numérico":
                issues["string numérico"] += 1
                examples["string numérico"].append((r.get("nro_remito"), v))
            if num is not None:
                if num < 0:
                    issues["negativo"] += 1
                    examples["negativo"].append((r.get("nro_remito"), v))
                elif num == 0:
                    issues["cero"] += 1
                    examples["cero"].append((r.get("nro_remito"), v))
                if field == "bultos" and isinstance(v, (int, float)) and not float(v).is_integer():
                    issues["no entero"] += 1
                    examples["no entero"].append((r.get("nro_remito"), v))
        print(f"\n{field}: {dict(issues) if issues else 'sin problemas'}")
        for why, ex in examples.items():
            print(f"  {why}: {ex[:5]}{' ...' if len(ex) > 5 else ''}")

    section("DESTINATARIO · campos vacíos o con espacios")
    empties = Counter()
    ex_empty = defaultdict(list)
    for r in data:
        d = r.get("destinatario")
        if not isinstance(d, dict):
            empties["destinatario inválido"] += 1
            ex_empty["destinatario inválido"].append(r.get("nro_remito"))
            continue
        for k in REQUIRED_STR:
            v = d.get(k)
            if not isinstance(v, str) or not v.strip():
                empties[f"{k} vacío/nulo"] += 1
                ex_empty[f"{k} vacío/nulo"].append(r.get("nro_remito"))
            elif v != v.strip():
                empties[f"{k} con espacios sobrantes"] += 1
        if not d.get("telefono"):
            empties["telefono vacío (opcional)"] += 1
    if empties:
        for k, n in empties.most_common():
            print(f"  {n:>4}  {k}  {ex_empty.get(k, [])[:5]}")
    else:
        print("  sin problemas")

    section("CÓDIGO POSTAL Y TELÉFONO · formatos")
    show_counter(Counter(
        re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", str(d.get("codigo_postal")))) for d in dests
    ))
    print("  (teléfono)")
    show_counter(Counter(
        re.sub(r"\d", "9", str(d.get("telefono"))) for d in dests
    ), limit=10)

    section("NRO_REMITO · formato y duplicados")
    refs = [r.get("nro_remito") for r in data]
    show_counter(Counter(
        re.sub(r"\d", "9", str(x)) for x in refs
    ))
    dup = {k: n for k, n in Counter(refs).items() if n > 1}
    print(f"\nnro_remito repetidos: {len(dup)}")
    for ref, n in dup.items():
        rows = [r for r in data if r.get("nro_remito") == ref]
        identical = all(r == rows[0] for r in rows)
        print(f"  {ref} x{n}  ({'idénticos' if identical else 'CON DATOS DISTINTOS'})")
        if not identical:
            for r in rows:
                print(f"    {json.dumps(r, ensure_ascii=False)}")
    spaced = [x for x in refs if isinstance(x, str) and x != x.strip()]
    print(f"nro_remito con espacios sobrantes: {len(spaced)}")

    section("OBSERVACIONES · valores no vacíos")
    obs = Counter(r.get("observaciones") for r in data if r.get("observaciones"))
    print(f"Con observaciones: {sum(obs.values())}/{len(data)}")
    show_counter(obs)

    section("CRUCE · remitos de Expreso Andino (según normalización simple)")
    andino = [r for r in data if "andino" in norm(r.get("transportista", ""))]
    print(f"Candidatos que contienen 'andino': {len(andino)}")
    print("Servicios:", dict(Counter(r.get("servicio") for r in andino)))
    print("Provincias:", dict(Counter((r.get("destinatario") or {}).get("provincia") for r in andino)))


if __name__ == "__main__":
    main()
