
import json
from pathlib import Path
import numpy as np
import tensorflow as tf
from PIL import Image

# 自動取得目前程式所在資料夾
BASE_DIR = Path(__file__).resolve().parent

# 載入模型
model = tf.keras.models.load_model(
    BASE_DIR / "food_classifier.keras",
    compile=False
)

# 載入類別名稱
with open(
    BASE_DIR / "class_names.json",
    "r",
    encoding="utf-8"
) as f:
    class_names = json.load(f)

# 載入模型設定
with open(
    BASE_DIR / "model_config.json",
    "r",
    encoding="utf-8"
) as f:
    config = json.load(f)


def predict_food(image, top_k=3):
    """回傳食材類別與預測信心分數。"""

    if not isinstance(image, Image.Image):
        image = Image.open(image)

    image = image.convert("RGB")

    # 使用與 TensorFlow 資料前處理相同的
    # Bilinear Resize 方式
    image_array = tf.image.resize(
        np.asarray(image, dtype=np.float32),
        config["image_size"],
        method="bilinear"
    )

    image_array = tf.expand_dims(
        image_array, axis=0
    )

    # 正規化已包含在模型內部
    probabilities = model(
        image_array,
        training=False
    ).numpy()[0]

    top_indices = np.argsort(
        -probabilities,
        kind="stable"
    )[:top_k]

    results = []

    for rank, idx in enumerate(top_indices, start=1):
        results.append({
            "Rank": rank,
            "Ingredient": class_names[idx],
            "Confidence": float(probabilities[idx])
        })

    return results
