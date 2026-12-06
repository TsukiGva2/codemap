# inventory.py

## Inventory

<details>
<summary>Everything · lines 1–38</summary>

```
"""Inventory helpers."""

import json
import os
import sys

LIMIT = 25


def load(path):
    with open(path) as fh:
        return json.load(fh)


def save(path, data):
    with open(path, "w") as fh:
        json.dump(data, fh)


def count(items):
    return sum(item["qty"] for item in items)


def report(items):
    lines = []
    for item in items:
        lines.append(item["name"])
    return "\n".join(lines)


def main():
    items = load("inv.json")
    print(count(items))
    print(report(items))


if __name__ == "__main__":
    sys.exit(main())
```

</details>
