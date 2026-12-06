"""Train YOLO-seg to segment the keyboard; copy best weights to a versioned filename.

  pip install -r requirements-yolo.txt            (plus a PyTorch build that matches your GPU)
  python -m scripts.keyboard.train_quad_localizer --data ../datasets/keyboard/quad_dataset/data.yaml
"""
import argparse, shutil
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--device", default="0", help="'0' for GPU, 'cpu' otherwise")
    ap.add_argument("--base", default="yolo11n-seg.pt")
    ap.add_argument("--output-name", default="keyboard_quad_seg_yolo11n_v1.pt",
                    help="Versioned .pt filename saved under keyboard_vision/weights/.")
    a = ap.parse_args()

    from ultralytics import YOLO
    root = Path(__file__).resolve().parents[2]
    model = YOLO(a.base)
    model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=a.device,
                project=str(root / "keyboard_vision" / "runs"), name="keyboard_quad_seg",
                flipud=0.0, degrees=10.0, perspective=0.0005, hsv_v=0.35, patience=20)
    best = Path(model.trainer.best)
    if Path(a.output_name).name != a.output_name or not a.output_name.endswith(".pt"):
        ap.error("--output-name must be a filename ending in .pt")
    dest = root / "keyboard_vision" / "weights" / a.output_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(best, dest)
    print("weights ->", dest)


if __name__ == "__main__":
    main()
