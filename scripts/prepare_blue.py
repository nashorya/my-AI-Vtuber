"""Build a separate VTS import folder from the supplied Blue-R15-HD Ready directory."""
import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from shutil import copyfile


def prepare(src: Path, dst: Path) -> None:
    model_file = "Blue-R15-HD.model3.json"
    model = json.loads((src / model_file).read_text(encoding="utf-8-sig"))
    files = model["FileReferences"]
    dst.mkdir(parents=True, exist_ok=False)

    def copy(path: str) -> str:
        origin = (src / path).resolve()
        if not origin.is_relative_to(src.resolve()):
            raise ValueError("Invalid asset path")
        copyfile(origin, dst / origin.name)
        return origin.name

    for key in ("Moc", "Physics", "DisplayInfo"):
        files[key] = copy(files[key])
    files["Textures"] = [copy(f) for f in files["Textures"]]
    for group in files["Motions"].values():
        for motion in group:
            motion["File"] = copy(motion["File"])

    # Expressions own the hand selector so consecutive animations cannot leave
    # the old prop on screen. These three tracks contain only the original
    # wrist, book and controller movement. Keep the source animations intact.
    for name in ("WaveHands", "ReadHands", "GameHands"):
        raw = dst / files["Motions"][name][0]["File"]
        motion = json.loads(raw.read_text(encoding="utf-8-sig"))
        curves = [c for c in motion["Curves"] if c["Id"] not in {"ParamGesture", "ParamGaming"}]
        lengths = [len(c["Segments"][2:]) for c in curves]
        if any(n % 3 for n in lengths) or any(
            kind not in (0, 2, 3) for curve in curves for kind in curve["Segments"][2::3]
        ):
            raise ValueError("Unexpected Blue hand animation format")
        motion["Curves"] = curves
        total = sum(lengths) // 3
        motion["Meta"].update(CurveCount=len(curves), TotalSegmentCount=total,
                              TotalPointCount=total + len(curves))
        path = dst / ("XS_" + raw.name)
        path.write_text(json.dumps(motion), encoding="utf-8")
        files["Motions"]["XS_" + name] = [{"File": path.name, "FadeInTime": 0.1, "FadeOutTime": 0.15}]

    # VTS can discover the expression files directly in the model folder.
    # Keep the originals and add only stage-owned variants. Do not freeze the jaw or blink.
    extra = []
    for expression in files["Expressions"]:
        filename = expression["File"] = copy(expression["File"])
        data = json.loads((dst / filename).read_text(encoding="utf-8-sig"))
        data["Parameters"] = [p for p in data["Parameters"] if p["Id"] not in
                              {"ParamMouthOpenY", "ParamEyeLOpen", "ParamEyeROpen"}]
        (dst / ("XS_" + filename)).write_text(json.dumps(data), encoding="utf-8")
        extra.append({"Name": "XS_" + expression["Name"], "File": "XS_" + filename})
    files["Expressions"].extend(extra)
    (dst / model_file).write_text(json.dumps(model, indent=2, ensure_ascii=False), encoding="utf-8")

    # The Cubism JSON reader rejects exponents, even in valid JSON. Expand
    # literal numbers only, preserve strings, and verify exact decimal equality.
    exponent = re.compile(r'(?<=[,:\[\s])-?\d+(?:\.\d+)?[eE][+-]?\d+(?=[,}\]\s])')
    for asset in dst.glob("*.json"):
        text = asset.read_text(encoding="utf-8-sig")
        fixed = exponent.sub(lambda m: format(Decimal(m.group()), "f"), text)
        if fixed != text:
            if json.loads(text, parse_float=Decimal) != json.loads(fixed, parse_float=Decimal):
                raise ValueError("JSON data changed during normalization")
            asset.write_text(fixed, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ready", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    prepare(args.ready, args.destination)
