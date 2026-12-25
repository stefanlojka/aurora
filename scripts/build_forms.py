"""Fill the pinned US federal blank forms with synthetic values (ADR 0011, slice 3).

    python scripts/build_forms.py                 # every form set, every split
    python scripts/build_forms.py us-medical-forms --split test
    python scripts/build_forms.py us-medical-forms-layout us-application-forms-layout

The layout sets (ml/datasets/layout_forms.py: training data for a layout-aware extractor
only) are built only when named.

The blank forms are downloaded by hand into data/external/forms/ (the agencies' sites refuse
scripted downloads); a missing file or one that doesn't match its pin in
ml/datasets/forms.py is refused, with the page to download it from. The filled forms, a scan
of each, and their gold values go to data/external/forms/filled/<set>/<split>/. Read them
with the production OCR next: `make external-forms` does both.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.datasets import forms, trial_forms  # noqa: E402


class FormMismatch(RuntimeError):
    pass


def blanks(form_set: forms.FormSet, data_dir: Path) -> dict[str, bytes]:
    """The verified blank forms, or FormMismatch naming every missing or changed file."""
    out, problems = {}, []
    folder = forms.forms_dir(data_dir)
    for form in form_set.forms:
        path = folder / form.file
        if not path.exists():
            problems.append(f"{path} is missing: download {form.key} from {form.page_url}")
            continue
        blob = path.read_bytes()
        actual = hashlib.sha256(blob).hexdigest()
        if actual != form.sha256:
            problems.append(f"{path} has SHA-256 {actual}, expected {form.sha256}: the agency "
                            f"may have revised {form.key}; not used")
            continue
        out[form.key] = blob
    if problems:
        raise FormMismatch("\n".join(problems))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sets", nargs="*", choices=[[], *sorted(trial_forms.ALL_SETS)],
                        help="default: every scored set (not the layout and trial sets)")
    parser.add_argument("--split", action="append", choices=forms.SPLITS,
                        help="repeatable; default: all")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "external")
    args = parser.parse_args(argv)
    for name in args.sets or sorted(forms.FORM_SETS):
        form_set = trial_forms.ALL_SETS[name]
        try:
            verified = blanks(form_set, args.data_dir)
        except FormMismatch as exc:
            print(exc, file=sys.stderr)
            return 2
        for split in args.split or forms.SPLITS:
            if not form_set.split_forms(split):
                continue
            path = forms.build(form_set, split, args.data_dir, verified)
            n = len(form_set.split_forms(split)) * forms.INSTANCES[split]
            print(f"{name} {split}: {n} filled forms -> {path.parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
