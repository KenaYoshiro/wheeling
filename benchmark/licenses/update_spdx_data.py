"""Refresh src/wheeling/licenses/spdx_data.json from the official SPDX lists.

    python benchmark/licenses/update_spdx_data.py --spdx-dir DIR

DIR holds licenses.json and exceptions.json from https://github.com/spdx/license-list-data (json/).
The normaliser uses the ids to recognise valid SPDX ids and the names to recognise licences
written out in full ("Eclipse Public License - v 2.0").
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

OUT = Path(__file__).parent.parent.parent / "src" / "wheeling" / "licenses" / "spdx_data.json"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spdx-dir", type=Path, required=True)
    args = ap.parse_args()
    lic = json.loads((args.spdx_dir / "licenses.json").read_text())
    exc = json.loads((args.spdx_dir / "exceptions.json").read_text())
    data = {
        "version": lic["licenseListVersion"],
        "licenses": {x["licenseId"]: [x["name"], int(x["isDeprecatedLicenseId"])]
                     for x in sorted(lic["licenses"], key=lambda x: x["licenseId"].lower())},
        "exceptions": {x["licenseExceptionId"]: x["name"]
                       for x in sorted(exc["exceptions"], key=lambda x: x["licenseExceptionId"].lower())},
    }
    lines = [f'"version":{json.dumps(data["version"])}']
    for key in ("licenses", "exceptions"):  # one entry per line keeps diffs readable
        body = ",\n".join(f"{json.dumps(k)}:{json.dumps(v, ensure_ascii=False)}" for k, v in data[key].items())
        lines.append(f'"{key}":{{\n{body}\n}}')
    OUT.write_text("{\n" + ",\n".join(lines) + "\n}\n")
    print(f"wrote {len(data['licenses'])} licences and {len(data['exceptions'])} exceptions "
          f"(SPDX list {data['version']}) to {OUT}")


if __name__ == "__main__":
    main()
