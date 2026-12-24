"""Export build/table.json from table.py and print a coverage summary."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from table import export_json, HIRAGANA, KATAKANA, HIRA_RANGE, KATA_RANGES  # noqa: E402


def main():
    out = pathlib.Path(r"C:/AIProject/build/table.json")
    export_json(out)
    hir_solid = sum(1 for v in HIRAGANA.values() if v[1] == "solid")
    hir_all = sum(1 for c in range(HIRA_RANGE[0], HIRA_RANGE[1] + 1) if c in HIRAGANA and HIRAGANA[c][0])
    kata_all = sum(1 for c, v in KATAKANA.items() if v[0])
    kata_none = sum(1 for c, v in KATAKANA.items() if not v[0])
    print(f"wrote {out} ({out.stat().st_size} bytes)")
    print(f"hiragana: {hir_all}/{HIRA_RANGE[1]-HIRA_RANGE[0]+1} codes assigned, {hir_solid} solid")
    print(f"katakana: {kata_all} assigned, {kata_none} unattributed")


if __name__ == "__main__":
    main()
