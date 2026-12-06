from __future__ import annotations

from collections import defaultdict

from app.core.config import get_settings
from app.models.schemas import FlaggedCell, RateSection
from app.services.grid_reconstructor import (
    CellRecord,
    ReconstructedSection,
    build_fat_range,
    format_fat_key,
    format_x_key,
)


def validate_section(
    section: ReconstructedSection,
    low_conf_threshold: float | None = None,
    outlier_threshold: float | None = None,
) -> tuple[RateSection, list[str], float]:
    """
    Validate a single milk-type section independently:
      1. Low OCR confidence check
      2. Per-section monotonicity along Fat (vertical) and LR/SNF (horizontal)
      3. 4-neighbor cross check for outlier spikes (e.g. 85.20 vs 35.20)
      4. Fat step continuity check (detects skipped rows across page breaks)
    Returns (RateSection, warnings, mean_confidence).
    """
    settings = get_settings()
    conf_limit = low_conf_threshold if low_conf_threshold is not None else settings.low_confidence_threshold
    diff_limit = outlier_threshold if outlier_threshold is not None else settings.neighbor_outlier_threshold

    grid_dict: dict[str, dict[str, float]] = {}
    lookup: dict[tuple[float, float], CellRecord] = {}

    for cell in section.cells:
        f = round(cell.fat, 1)
        x = round(cell.x, 2)
        key = (f, x)
        # Keep higher-confidence entry if duplicate row appeared across overlapping page margins
        if key not in lookup or cell.confidence > lookup[key].confidence:
            lookup[key] = cell

    sorted_fats = sorted({k[0] for k in lookup})
    sorted_xs = sorted(section.x_values) if section.x_values else sorted({k[1] for k in lookup})

    for f in sorted_fats:
        f_key = format_fat_key(f)
        row_map: dict[str, float] = {}
        for x in sorted_xs:
            rec = lookup.get((f, round(x, 2)))
            if rec is not None:
                row_map[format_x_key(x)] = rec.value
        if row_map:
            grid_dict[f_key] = row_map

    flagged_map: dict[tuple[float, float], FlaggedCell] = {}
    warnings: list[str] = []

    def add_flag(
        rec: CellRecord,
        reason: str,
        suggested: float | None = None,
    ) -> None:
        key = (round(rec.fat, 1), round(rec.x, 2))
        if key in flagged_map:
            existing = flagged_map[key]
            if reason not in existing.reason:
                existing.reason = f"{existing.reason}; {reason}"
            if existing.suggested_value is None and suggested is not None:
                existing.suggested_value = suggested
            return
        flagged_map[key] = FlaggedCell(
            page=rec.page,
            fat=round(rec.fat, 1),
            x=rec.x,
            value=rec.value,
            suggested_value=suggested,
            confidence=round(rec.confidence, 3),
            reason=reason,
        )

    # Check 1: Missing Fat steps (continuity check across pages)
    fat_range = build_fat_range(sorted_fats)
    if len(sorted_fats) >= 2:
        for i in range(len(sorted_fats) - 1):
            gap = round(sorted_fats[i + 1] - sorted_fats[i], 1)
            if gap > round(fat_range.step * 1.5, 2):
                warnings.append(
                    f"{section.milk_type}: Missing Fat row(s) between {sorted_fats[i]:.1f} and {sorted_fats[i+1]:.1f}."
                )

    # Check 2: Low OCR confidence
    low_conf_count = 0
    for rec in lookup.values():
        if rec.confidence < conf_limit:
            low_conf_count += 1
            add_flag(rec, f"Low OCR clarity ({rec.confidence:.2f} < {conf_limit:.2f}).")

    # Check 3: 4-Neighbor Cross Check (catches digit misreads like 8 vs 3 or 9 vs 4)
    outlier_count = 0
    outlier_keys: set[tuple[float, float]] = set()
    max_f_gap = round(fat_range.step * 1.5, 2)
    for f_idx, f in enumerate(sorted_fats):
        for x_idx, x in enumerate(sorted_xs):
            rec = lookup.get((f, round(x, 2)))
            if rec is None:
                continue

            up = (
                lookup.get((sorted_fats[f_idx - 1], round(x, 2)))
                if f_idx > 0 and round(f - sorted_fats[f_idx - 1], 2) <= max_f_gap
                else None
            )
            dn = (
                lookup.get((sorted_fats[f_idx + 1], round(x, 2)))
                if f_idx < len(sorted_fats) - 1 and round(sorted_fats[f_idx + 1] - f, 2) <= max_f_gap
                else None
            )
            lt = lookup.get((f, round(sorted_xs[x_idx - 1], 2))) if x_idx > 0 else None
            rt = lookup.get((f, round(sorted_xs[x_idx + 1], 2))) if x_idx < len(sorted_xs) - 1 else None

            neighbors = [n.value for n in (up, dn, lt, rt) if n is not None]

            # Use opposing pairs when available for unbiased linear interpolation
            opposing_vals: list[float] = []
            if up and dn:
                opposing_vals.append((up.value + dn.value) / 2.0)
            if lt and rt:
                opposing_vals.append((lt.value + rt.value) / 2.0)

            expected = (
                sum(opposing_vals) / len(opposing_vals)
                if opposing_vals
                else (sum(neighbors) / len(neighbors) if neighbors else None)
            )
            if expected is not None and abs(rec.value - expected) > diff_limit:
                # Only flag if neighbors themselves are relatively smooth (not a valid step jump across all neighbors)
                if len(opposing_vals) >= 1 or (len(neighbors) >= 3 and (max(neighbors) - min(neighbors)) <= diff_limit * 2.5):
                    outlier_count += 1
                    outlier_keys.add((f, round(x, 2)))
                    suggested = round(expected, 2)
                    add_flag(
                        rec,
                        f"Outlier vs neighbors (expected ~{suggested:.2f}, got {rec.value:.2f}).",
                        suggested=suggested,
                    )

    # Check 4: Per-section Monotonicity (non-decreasing along Fat and X)
    mono_drops = 0
    for f_idx, f in enumerate(sorted_fats):
        for x_idx, x in enumerate(sorted_xs):
            key = (f, round(x, 2))
            if key in outlier_keys:
                continue
            rec = lookup.get(key)
            if rec is None:
                continue

            if f_idx > 0:
                prev_key = (sorted_fats[f_idx - 1], round(x, 2))
                prev_f = lookup.get(prev_key)
                if prev_f is not None and prev_key not in outlier_keys and rec.value + 1e-6 < prev_f.value:
                    mono_drops += 1
                    add_flag(
                        rec,
                        f"Price dropped vs lower Fat {prev_f.fat:.1f} ({prev_f.value:.2f} -> {rec.value:.2f}).",
                    )

            if x_idx > 0:
                prev_x_key = (f, round(sorted_xs[x_idx - 1], 2))
                prev_x = lookup.get(prev_x_key)
                if prev_x is not None and prev_x_key not in outlier_keys and rec.value + 1e-6 < prev_x.value:
                    mono_drops += 1
                    add_flag(
                        rec,
                        f"Price dropped vs lower axis {format_x_key(prev_x.x)} ({prev_x.value:.2f} -> {rec.value:.2f}).",
                    )

    if low_conf_count:
        warnings.append(f"{section.milk_type}: {low_conf_count} cell(s) had low OCR confidence.")
    if outlier_count:
        warnings.append(f"{section.milk_type}: {outlier_count} cell(s) flagged as neighbor outliers.")
    if mono_drops:
        warnings.append(f"{section.milk_type}: {mono_drops} monotonicity price drop(s) detected.")

    all_confs = [r.confidence for r in lookup.values()]
    mean_conf = round(sum(all_confs) / len(all_confs), 3) if all_confs else 0.0

    flagged_list = sorted(flagged_map.values(), key=lambda c: (c.page, c.fat, c.x))
    return (
        RateSection(
            milk_type=section.milk_type,
            banner_text=section.banner_text,
            fat_range=fat_range,
            x_values=sorted_xs,
            grid=grid_dict,
            flagged_cells=flagged_list,
        ),
        warnings,
        mean_conf,
    )
