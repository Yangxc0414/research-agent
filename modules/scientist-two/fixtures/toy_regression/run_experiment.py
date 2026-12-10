import json
import pathlib
import sys

from solution import predict

xs = [float(i) for i in range(20)]
ys = [2.0 * x + 1.0 for x in xs]
preds = predict(xs)
mse = sum((a - b) ** 2 for a, b in zip(preds, ys)) / len(ys)
out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
(out / "metrics.json").write_text(json.dumps({"score": -mse, "mse": mse}) + "\n", encoding="utf-8")
