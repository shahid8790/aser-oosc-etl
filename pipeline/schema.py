"""Schema resilience: plain-Python logic shared by the profiler, the ingest step
and the Spark job. No Spark or pandas imports here, so it is fast to unit-test.

Key ideas
- Each survey year is a folder data/raw/<year>/ with any number of files.
- A file is assigned to a *logical table* (child, household, ...) by regex on its
  name, so file names may change year to year.
- Each raw column is matched to a *canonical column* through an alias list.
- Missing optional tables/columns become NULL; missing REQUIRED ones block the year.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SOURCE_EXTENSIONS = {".xlsx", ".xls", ".csv"}
VALID_TYPES = {"id", "string", "int", "float", "flag", "gender", "area"}
RESERVED = {"year"}  # partition column; a raw column with this name is renamed


class SchemaError(Exception):
    """Raised when a year cannot be ingested safely."""


# ----------------------------------------------------------------------------
# Names
# ----------------------------------------------------------------------------
def sanitize(name) -> str:
    """'Child Age ' -> 'child_age'. Same rule for raw columns and aliases."""
    s = re.sub(r"[^0-9a-z]+", "_", str(name).strip().lower()).strip("_")
    return s or "col"


def sanitize_columns(columns) -> list[str]:
    """Sanitize and de-duplicate ('age', 'Age ' -> 'age', 'age_2'); avoid reserved names."""
    out, seen = [], {}
    for c in columns:
        s = sanitize(c)
        if s in RESERVED:
            s = f"src_{s}"
        if s in seen:
            seen[s] += 1
            s = f"{s}_{seen[s]}"
        else:
            seen[s] = 1
        out.append(s)
    return out


def normalize_alias(alias) -> str:
    """'HHID' -> 'hhid'; composite key 'VCode + HCounter' -> 'vcode+hcounter';
    one-hot set 'ReadingBeginner|ReadingStory' -> 'readingbeginner|readingstory'."""
    sep = "|" if "|" in str(alias) else "+"
    return sep.join(sanitize(p) for p in str(alias).split(sep))


def alias_parts(alias: str) -> list[str]:
    return re.split(r"[+|]", alias)


def normalize_district_name(name) -> str | None:
    """'D.G. Khan ' -> 'D G KHAN'. The Spark job applies the identical rule."""
    if name is None:
        return None
    s = re.sub(r"[^A-Z0-9 ]", " ", str(name).upper())
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def load_district_aliases(path: Path) -> dict[str, str]:
    """variant -> canonical, both normalized. Missing file = no aliases."""
    path = Path(path)
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = {}
    for r in rows:
        v, c = normalize_district_name(r.get("variant")), normalize_district_name(r.get("canonical"))
        if v and c:
            out[v] = c
    return out


# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
def load_config(path) -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    validate_config(cfg)
    # Pre-sanitize aliases once so every caller matches the same way.
    for t in cfg["tables"].values():
        for spec in t["columns"].values():
            spec["aliases"] = [normalize_alias(a) for a in spec.get("aliases", [])]
            spec.setdefault("required", False)
        t.setdefault("required", False)
        t["_regex"] = [re.compile(p, re.IGNORECASE) for p in t.get("file_patterns", [])]
    # year_overrides: {year: {table: {canonical: "alias"}}} -> spec["by_year"] = {year: alias}
    for y, tables in (cfg.get("year_overrides") or {}).items():
        for tname, cols in (tables or {}).items():
            if tname not in cfg["tables"]:
                raise SchemaError(f"year_overrides[{y}]: unknown table '{tname}'")
            for canon, alias in (cols or {}).items():
                spec = cfg["tables"][tname]["columns"].get(canon)
                if spec is None:
                    raise SchemaError(f"year_overrides[{y}].{tname}: unknown column '{canon}'")
                spec.setdefault("by_year", {})[int(y)] = normalize_alias(alias)
    cfg.setdefault("file_overrides", {})
    cfg["file_overrides"] = {int(y): v for y, v in (cfg["file_overrides"] or {}).items()}
    return cfg


def validate_config(cfg: dict) -> None:
    problems = []
    tables = cfg.get("tables") or {}
    if "child" not in tables:
        problems.append("config must define a 'child' table")
    for tname, t in tables.items():
        cols = t.get("columns") or {}
        if not cols:
            problems.append(f"{tname}: no columns")
        alias_owner = {}
        for canon, spec in cols.items():
            if spec.get("type") not in VALID_TYPES:
                problems.append(f"{tname}.{canon}: type must be one of {sorted(VALID_TYPES)}")
            for a in spec.get("aliases", []):
                a = normalize_alias(a)
                if a in alias_owner:
                    problems.append(f"{tname}: alias '{a}' used by both {alias_owner[a]} and {canon}")
                alias_owner[a] = canon
        fb = t.get("fallback_source")
        if fb and fb not in tables:
            problems.append(f"{tname}: fallback_source '{fb}' is not a table")
    if problems:
        raise SchemaError("Invalid schema_map.yaml:\n  " + "\n  ".join(problems))


# ----------------------------------------------------------------------------
# Years and files
# ----------------------------------------------------------------------------
def discover_years(raw_root) -> list[int]:
    root = Path(raw_root)
    if not root.exists():
        return []
    return sorted(int(p.name) for p in root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}", p.name))


def parse_years(values) -> list[int]:
    """Accept ['2013', '2014'] or ['2013,2014'] (handy for cloud pipelines)."""
    years = []
    for v in values or []:
        years += [int(x) for x in str(v).replace(";", ",").split(",") if x.strip()]
    return sorted(set(years))


def list_source_files(year_dir) -> list[Path]:
    d = Path(year_dir)
    return sorted(p for p in d.iterdir()
                  if p.is_file() and p.suffix.lower() in SOURCE_EXTENSIONS and not p.name.startswith("~$"))


def match_files(files, cfg, year) -> tuple[dict[str, Path], list[Path]]:
    """Assign files to logical tables. Returns ({table: file}, unmatched_files).
    Raises SchemaError on ambiguity so a wrong file is never loaded silently."""
    files = [Path(f) for f in files]
    overrides = cfg["file_overrides"].get(int(year), {}) or {}
    by_name = {f.name.lower(): f for f in files}
    assigned: dict[str, Path] = {}
    used: dict[Path, str] = {}
    errors = []

    for table, fname in overrides.items():
        if table not in cfg["tables"]:
            errors.append(f"file_overrides[{year}] names unknown table '{table}'")
            continue
        f = by_name.get(str(fname).lower())
        if f is None:
            errors.append(f"file_overrides[{year}].{table}: '{fname}' not found")
            continue
        assigned[table] = f
        used[f] = table

    for table, t in cfg["tables"].items():
        if table in assigned:
            continue
        hits = [f for f in files if f not in used and any(r.search(f.stem) for r in t["_regex"])]
        if len(hits) > 1:
            errors.append(f"{year}: several files match table '{table}': {[h.name for h in hits]} "
                          f"-> pin one in file_overrides")
        elif hits:
            assigned[table] = hits[0]
            used[hits[0]] = table

    # a file matched by two tables' patterns (e.g. 'household_child.xlsx')
    pinned = {assigned[t] for t in overrides if t in assigned}
    for f in files:
        if f in pinned:
            continue
        claimers = [tn for tn, t in cfg["tables"].items()
                    if tn not in overrides and any(r.search(f.stem) for r in t["_regex"])]
        if len(claimers) > 1:
            errors.append(f"{year}: file '{f.name}' matches several tables {claimers} "
                          f"-> pin it in file_overrides")
    if errors:
        raise SchemaError("\n".join(errors))
    unmatched = [f for f in files if f not in used]
    return assigned, unmatched


# ----------------------------------------------------------------------------
# Columns
# ----------------------------------------------------------------------------
@dataclass
class Coverage:
    table: str
    found: dict[str, list[str]] = field(default_factory=dict)  # canonical -> matching raw columns
    missing: list[str] = field(default_factory=list)
    missing_required: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)          # raw columns no alias claims


def aliases_for(spec: dict, year: int | None) -> list[str]:
    """A year override replaces the alias list for that year only."""
    if year is not None and int(year) in spec.get("by_year", {}):
        return [spec["by_year"][int(year)]]
    return spec["aliases"]


def column_coverage(table: str, raw_columns, cfg, year: int | None = None) -> Coverage:
    raw = list(raw_columns)
    present = set(raw)
    cov = Coverage(table)
    claimed = set()
    for canon, spec in cfg["tables"][table]["columns"].items():
        # a composite alias 'a+b' counts only if every part exists
        hits = [a for a in aliases_for(spec, year) if all(p in present for p in alias_parts(a))]
        claimed.update(p for a in hits for p in alias_parts(a))
        if hits:
            cov.found[canon] = hits
        else:
            cov.missing.append(canon)
            if spec["required"]:
                cov.missing_required.append(canon)
    meta = {"_source_file", "_row_number", "_ingested_at"}
    cov.unmapped = [c for c in raw if c not in claimed and c not in meta]
    return cov


@dataclass
class YearPlan:
    year: int
    files: dict[str, Path]
    unmatched: list[Path]
    coverage: dict[str, Coverage]
    errors: list[str]
    warnings: list[str]
    district_routes: list[str]

    @property
    def ok(self) -> bool:
        return not self.errors


def plan_year(year: int, files: dict[str, Path], unmatched, columns_by_table: dict[str, list[str]],
              cfg) -> YearPlan:
    """Decide whether a year is safe to ingest, given each matched file's (sanitized) columns."""
    errors, warnings = [], []
    coverage = {t: column_coverage(t, cols, cfg, year) for t, cols in columns_by_table.items()}

    for tname, t in cfg["tables"].items():
        fb = t.get("fallback_source")
        if tname in coverage:
            cov = coverage[tname]
            if cov.missing_required:
                errors.append(f"{tname}: required column(s) missing: {cov.missing_required}")
        elif fb and fb in columns_by_table:
            cov = column_coverage(tname, columns_by_table[fb], cfg, year)
            coverage[tname] = cov
            warnings.append(f"{tname}: no file this year; reading its columns from the '{fb}' file")
            if cov.missing_required:
                errors.append(f"{tname}: no file, and fallback '{fb}' lacks {cov.missing_required}")
        elif t["required"]:
            errors.append(f"required table '{tname}' has no file")
        else:
            warnings.append(f"{tname}: no file this year (optional; its columns will be NULL)")

    routes = district_routes(coverage)
    if not routes:
        errors.append("no way to place children in a district (see district_routes in pipeline/schema.py)")
    return YearPlan(year, files, list(unmatched), coverage, errors, warnings, routes)


def district_routes(coverage: dict[str, Coverage]) -> list[str]:
    """Which join paths can give a child a district name this year?"""
    def has(t, c):
        return t in coverage and c in coverage[t].found
    name_from_id = has("district", "district_id") and has("district", "district_name")
    routes = []
    if has("household", "district_name"):
        routes.append("household.district_name")
    if has("household", "district_id") and name_from_id:
        routes.append("household.district_id -> district")
    if has("village", "village_id") and (has("village", "district_name") or (has("village", "district_id") and name_from_id)):
        if has("household", "village_id"):
            routes.append("household.village_id -> village")
        if has("household", "village_survey_id") and has("village_survey", "village_id"):
            routes.append("household -> village_survey -> village")
    if has("child", "district_name"):
        routes.append("child.district_name")
    return routes
