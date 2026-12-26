"""Offline scoring only. Run from backend with uv run python -m scripts.benchmark."""
import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from itertools import product, zip_longest
from pathlib import Path
from statistics import median
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, Field, StrictBool, ValidationError

from app.config import BACKEND_DIR
from app.math_engine import audit_math
from app.schemas import Quote
from scripts.privacy_preflight import preflight, verify_png

ROOT = BACKEND_DIR / "fixtures/raw/benchmark"
GRID = dict(zip("ABCDEFGHI", product(("garage", "landlord", "contractor"),
                                     ("printed", "handwritten", "screenshot")), strict=True))
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Number = Annotated[Decimal, Field(allow_inf_nan=False)]
Count = Annotated[int, Field(strict=True, ge=0)]
Flag = Annotated[str, Field(pattern=(
    r"^(ITEMS_INCONCLUSIVE|ROW_ARITHMETIC_MISMATCH|DUPLICATE_ROW|SUBTOTAL_INCONCLUSIVE|"
    r"SUBTOTAL_MISMATCH|TAX_INCONCLUSIVE|TAX_RATE_MISMATCH|POSSIBLE_DOUBLE_GST|"
    r"GROSS_ROWS_INCONCLUSIVE|NEGATIVE_AMOUNT_REVIEW|DISCOUNT_INCONCLUSIVE|DISCOUNT_CONFLICT|"
    r"TOTAL_INCONCLUSIVE|TOTAL_MISMATCH)(:[1-9][0-9]*(,[1-9][0-9]*)*)?$"
))]


class Reading(BaseModel, extra="forbid"):
    rows: list[tuple[Number | None, Number | None, Number | None, StrictBool]]
    taxes: list[tuple[Number | None, Number | None, Number | None]]
    subtotal: Number | None
    discount: Number | None
    total: Number | None
    flags: list[Flag]

    @classmethod
    def from_quote(cls, quote: Quote):
        positions = {row.id: i for i, row in enumerate(quote.line_items, 1)}
        flags = []
        for finding in audit_math(quote)[0]:
            indexes = [positions[key] for key in finding.row_ids]
            if finding.tax_index is not None:
                indexes = [finding.tax_index + 1]
            flags.append(finding.code + (":" + ",".join(map(str, indexes)) if indexes else ""))
        return cls(rows=[(r.quantity, r.rate, r.amount, r.readable) for r in quote.line_items],
                   taxes=[(t.taxable_base, t.rate_percent, t.amount) for t in quote.tax_lines],
                   subtotal=quote.subtotal_stated, discount=quote.discount, total=quote.total_stated,
                   flags=flags)


class Case(BaseModel, extra="forbid"):
    consent: StrictBool
    visually_redacted: StrictBool
    reviewed_sha256: Digest
    ambiguous_rows: list[Annotated[int, Field(gt=0)]]
    gold: Reading


class Run(BaseModel, extra="forbid"):
    mode: Literal["basic", "advanced"]
    manifest_sha256: Digest
    image_sha256: Digest
    elapsed_ms: Count
    cost_inr: Annotated[Number, Field(ge=0)] | None
    corrections: Count | None
    abstentions: Count | None
    failure: Literal["timeout", "provider", "unreadable", "invalid_response", "budget"] | None
    observed: Reading | None


def initialize(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    blank = dict(rows=[], taxes=[], subtotal=None, discount=None, total=None, flags=[])
    template = {key: dict(consent=False, visually_redacted=False, reviewed_sha256="",
                          ambiguous_rows=[], gold=blank) for key in GRID}
    with (root / "manifest.json").open("x", encoding="utf8") as file:
        json.dump(template, file, indent=2)


class Blocked(ValueError):
    """Only include predefined slot letters and fixed diagnostics."""


def checked(root: Path):
    raw = (root / "manifest.json").read_bytes()
    manifest = json.loads(raw, parse_float=Decimal)
    if not isinstance(manifest, dict) or set(manifest) != set(GRID):
        raise Blocked("Expected exactly slots A through I.")
    cases = {}
    seen = set()
    for key in GRID:
        try:
            case = Case.model_validate(manifest[key])
        except ValidationError:
            raise Blocked(f"{key}: complete the numeric key and reviewed SHA256.") from None
        if not case.consent or not case.visually_redacted:
            raise Blocked(f"{key}: consent and visual review required.")
        gold = case.gold
        if not gold.rows or any(i > len(gold.rows) for i in case.ambiguous_rows):
            raise Blocked(f"{key}: invalid gold rows.")
        try:
            digest = verify_png(root / f"{key}.png")
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            raise Blocked(f"{key}: missing or unsafe PNG. Check format and metadata.") from None
        if digest != case.reviewed_sha256 or digest in seen:
            raise Blocked(f"{key}: changed or duplicate image.")
        seen.add(digest)
        cases[key] = case
    if not any(not c.gold.flags and c.gold.total is not None and
               all(r[3] and r[2] is not None for r in c.gold.rows) for c in cases.values()):
        raise Blocked("Missing clean control.")
    return cases, hashlib.sha256(raw).hexdigest()


def score(pairs: list[tuple[Reading, Run]]) -> dict:
    counts = Counter()
    failures = Counter()
    times = []
    costs = []
    for gold, run in pairs:
        times.append(run.elapsed_ms)
        if run.cost_inr is not None:
            costs.append(run.cost_inr)
        got = run.observed
        if (got is None) != (run.failure is not None):
            raise ValueError("missing observation or failure")
        if run.failure:
            failures[run.failure] += 1
        counts["documents"] += 1
        counts["printed_totals"] += gold.total is not None
        counts["exact_totals"] += gold.total is not None and got is not None and got.total == gold.total
        counts["exact_tax_tables"] += got is not None and got.taxes == gold.taxes
        counts["exact_summary"] += got is not None and (
            got.subtotal, got.discount, got.total) == (gold.subtotal, gold.discount, gold.total)
        for expected, observed in zip_longest(gold.rows, got.rows if got else []):
            counts["row_slots"] += 1
            counts["exact_rows"] += observed == expected
            counts["extra_rows"] += expected is None
            counts["missing_rows"] += observed is None
        truth, actual = Counter(gold.flags), Counter(got.flags if got else [])
        counts["false_flags"] += (actual - truth).total()
        counts["missed_flags"] += (truth - actual).total()
        counts["matched_flags"] += (truth & actual).total()
        for key in ("abstentions", "corrections"):
            value = getattr(run, key)
            counts[key + "_reported"] += value is not None
            counts[key] += value or 0
    return dict(counts, failures=dict(failures), median_ms=median(times),
                cost_inr=str(sum(costs)) if len(costs) == len(pairs) else None)


def paired(root: Path, cases: dict[str, Case], digest: str):
    result = {}
    for mode in ("basic", "advanced"):
        pairs = []
        for key, case in cases.items():
            run = Run.model_validate_json((root / f"{key}.{mode}.json").read_bytes())
            if (run.mode, run.manifest_sha256, run.image_sha256) != (mode, digest, case.reviewed_sha256):
                raise ValueError("unpaired run")
            pairs.append((case.gold, run))
        result[mode] = {"overall": score(pairs)}
        for medium in ("printed", "handwritten", "screenshot"):
            result[mode][medium] = score([pair for pair, key in zip(pairs, cases, strict=True)
                                          if GRID[key][1] == medium])
    return result


def demo():
    # Independent numeric keys for the three bundled synthetic estimates.
    answers = {
        "garage": ([8500, 3200, 2400, 1500], 16000, 2880, 18880, ["SUBTOTAL_MISMATCH"]),
        "landlord": ([28000, 5500, 900, 900], 35300, 6354, 41654, ["DUPLICATE_ROW:3,4"]),
        "contractor": ([24000, 2900, 6000, None], 34100, 6138, 40238,
                       ["ROW_ARITHMETIC_MISMATCH:2", "SUBTOTAL_INCONCLUSIVE:4",
                        "TAX_INCONCLUSIVE", "POSSIBLE_DOUBLE_GST:3"]),
    }
    for name, (amounts, subtotal, tax, total, flags) in answers.items():
        path = BACKEND_DIR / "fixtures/samples" / ("synthetic_" + name) / "extract.json"
        observed = Reading.from_quote(Quote.model_validate_json(path.read_bytes()))
        if ([r[2] for r in observed.rows] != amounts or observed.subtotal != subtotal
                or observed.total != total or observed.taxes != [(None, 18, tax)]
                or Counter(observed.flags) != Counter(flags)):
            raise ValueError("fixture drift")
    print("PASS: 3 synthetic ledgers, 12 row amounts, taxes, subtotals, totals and math flags. No OCR.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["demo", "init", "check", "score"])
    command = parser.parse_args().command
    try:
        preflight()
        if command == "demo":
            return demo()
        if command == "init":
            initialize(ROOT)
            print("Prepared private nine-case template. Review every case before check.")
            return
        cases, digest = checked(ROOT)
        if command == "check":
            print("Local checks passed. No upload authorized. Manifest SHA256", digest)
        else:
            print(json.dumps(paired(ROOT, cases, digest), indent=2))
    except Blocked as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
    except FileExistsError:
        raise SystemExit("Template already exists. No overwrite.")
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        # Validation errors may contain private paths, keys and submitted values.
        raise SystemExit("BLOCKED: verify local exclusions, manifest, images and paired records. See BENCHMARK.md.") from None


if __name__ == "__main__":
    main()
