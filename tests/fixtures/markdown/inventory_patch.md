_feature\_branch_

# inventory.py

_modified · 3 hunks · +7 −9_

## Setup

<details>
<summary>🟡 Imports and settings · +2 −1 · lines 1–7</summary>

```diff
 """Inventory helpers."""
 
 import json
 import os
+import sys
 
-LIMIT = 10
+LIMIT = 25
```

</details>

## Helpers

<details>
<summary>🟡 File access · +1 −4 · lines 10–21</summary>

```diff
 def load(path):
     with open(path) as fh:
         return json.load(fh)
 
 
 def save(path, data):
     with open(path, "w") as fh:
         json.dump(data, fh)
 
 
 def count(items):
-    total = 0
-    for item in items:
-        total += item["qty"]
-    return total
+    return sum(item["qty"] for item in items)
```

</details>

<details>
<summary>🟡 Reporting · +2 −4 · lines 24–34</summary>

```diff
 def report(items):
     lines = []
     for item in items:
         lines.append(item["name"])
     return "\n".join(lines)
 
 
-def cleanup(path):
-    os.remove(path)
-
-
 def main():
     items = load("inv.json")
     print(count(items))
     print(report(items))
+
+
```

</details>

## Main

<details>
<summary>🟡 Entry point · +2 −0 · lines 37–38</summary>

```diff
+if __name__ == "__main__":
+    sys.exit(main())
```

</details>
