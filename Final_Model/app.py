import io
import base64
from pathlib import Path
import streamlit as st
import requests
from collections import Counter
from PIL import Image

# 直接匯入組員寫好的預測函式與類別清單
from predict_food import predict_food, class_names

# ==========================================
# 1. 頁面設定與對照表
# ==========================================
st.set_page_config(
    page_title="智慧食譜助理",
    page_icon="🍳",
    layout="wide"
)


def load_css(css_filename: str):
    css_path = Path(__file__).parent / css_filename
    if css_path.exists():
        css_text = css_path.read_text(encoding="utf-8")
        st.markdown(f"<style>\n{css_text}\n</style>", unsafe_allow_html=True)


load_css("food.css")

# 模型類別 -> 中文顯示名稱
ZH_NAME_MAP = {
    "Banana": "香蕉",
    "Broccoli": "花椰菜",
    "Carrot": "紅蘿蔔",
    "Corn": "玉米",
    "Egg": "雞蛋",
    "Eggplant": "茄子",
    "Potato": "馬鈴薯",
    "Tomato": "番茄",
}

# 模型類別 -> TheMealDB API 搜尋關鍵字
API_NAME_MAP = {
    "Banana": "banana",
    "Broccoli": "broccoli",
    "Carrot": "carrots",
    "Corn": "sweetcorn",
    "Egg": "egg",
    "Eggplant": "aubergine",
    "Potato": "potatoes",
    "Tomato": "tomato",
}

# 基本調味料關鍵字（包含這些字眼即視為基本調味料）
BASIC_SEASONING_KEYWORDS = [
    "salt", "water", "oil", "sugar", "butter",
    "black pepper", "white pepper", "ground pepper"
]

# 初始化 Session State（存放已確認的食材清單）
if "ingredients_list" not in st.session_state:
    st.session_state.ingredients_list = []


# ==========================================
# 2. 輔助函式：調味料判斷 & 烹飪方式分類
# ==========================================
def is_basic_seasoning(ing_clean: str) -> bool:
    """判斷材料是否為基本調味料（避免誤濾甜椒 bell/red/yellow pepper）。"""
    if ing_clean == "pepper":
        return True
    return any(kw in ing_clean for kw in BASIC_SEASONING_KEYWORDS)


def detect_cooking_methods(instructions: str):
    """根據料理步驟關鍵字自動標記烹飪方式與是否需要烤箱。"""
    text = (instructions or "").lower()
    tags = []
    needs_oven = False

    if any(kw in text for kw in ["oven", "bake", "roast", "broil", "preheat"]):
        tags.append("🔥 需烤箱")
        needs_oven = True
    if "air fryer" in text:
        tags.append("🌪️ 需氣炸鍋")
    if any(kw in text for kw in ["pan", "skillet", "fry", "saute", "sauté", "boil", "simmer", "pot", "wok", "saucepan"]):
        tags.append("🍳 鍋具／爐火")

    if not tags:
        tags.append("🥗 簡易／免開火")

    return tags, needs_oven


# ==========================================
# 3. TheMealDB API 搜尋與智慧排序函式
# ==========================================
@st.cache_data(ttl=600, show_spinner=False)
def search_and_rank_recipes(selected_classes):
    """根據已確認的食材清單搜尋 TheMealDB 並依吻合率排序（回傳最多 15 道供前端篩選）。"""
    selected_queries = [API_NAME_MAP[c] for c in selected_classes if c in API_NAME_MAP]
    if not selected_queries:
        return []

    # 統計每道料理命中的食材次數（去重複 + 初篩）
    meal_hits = Counter()
    for q in selected_queries:
        url = f"https://www.themealdb.com/api/json/v1/1/filter.php?i={q}"
        try:
            res = requests.get(url, timeout=10).json()
            meals = res.get("meals") or []
            for m in meals:
                meal_hits[m["idMeal"]] += 1
        except Exception:
            continue

    if not meal_hits:
        return []

    # 簡易詞根處理（如 potatoes -> potato, sweetcorn -> corn）
    user_roots = [
        q.replace("sweetcorn", "corn").rstrip("s").rstrip("e")
        if q in ("potatoes", "carrots")
        else q.replace("sweetcorn", "corn")
        for q in selected_queries
    ]

    ranked_recipes = []
    # 取命中數最高的前 15 道抓完整材料表
    for meal_id, _ in meal_hits.most_common(15):
        detail_url = f"https://www.themealdb.com/api/json/v1/1/lookup.php?i={meal_id}"
        try:
            meal_data = requests.get(detail_url, timeout=10).json().get("meals")
            if not meal_data:
                continue
            meal = meal_data[0]
        except Exception:
            continue

        # 擷取料理所需材料（將主食材與基本調味料分開記錄）
        recipe_ings = []
        seasonings = []
        full_ingredients_display = []
        for i in range(1, 21):
            ing = meal.get(f"strIngredient{i}")
            measure = meal.get(f"strMeasure{i}") or ""
            if ing and ing.strip():
                ing_clean = ing.strip().lower()
                full_ingredients_display.append(f"{ing.strip()} ({measure.strip()})")
                if is_basic_seasoning(ing_clean):
                    seasonings.append(ing_clean)
                else:
                    recipe_ings.append(ing_clean)

        if not recipe_ings:
            continue

        # 比對已有與還需準備的食材
        matched = []
        missing = []
        for r_ing in recipe_ings:
            if any(root in r_ing for root in user_roots):
                matched.append(r_ing)
            else:
                missing.append(r_ing)

        match_rate = (len(matched) / len(recipe_ings)) * 100
        instructions = meal.get("strInstructions", "無料理步驟資料")
        method_tags, needs_oven = detect_cooking_methods(instructions)

        ranked_recipes.append({
            "name": meal["strMeal"],
            "match_rate": match_rate,
            "matched": matched,
            "missing": missing,
            "seasonings": seasonings,
            "missing_count": len(missing),
            "thumb": meal["strMealThumb"],
            "instructions": instructions,
            "youtube": meal.get("strYoutube") or "",
            "source": meal.get("strSource") or "",
            "full_ingredients": full_ingredients_display,
            "method_tags": method_tags,
            "needs_oven": needs_oven,
        })

    # 智慧排序：吻合率由高到低，同分則還需準備數由少到多
    ranked_recipes.sort(key=lambda x: (-x["match_rate"], x["missing_count"]))
    return ranked_recipes


# ==========================================
# 4. 介面排版
# ==========================================
st.markdown("""
<div class="kitchen-hero">
  <div class="kitchen-plate">
    <div class="kitchen-brand">The Little Kitchen</div>
    <h1>智慧食譜助理</h1>
    <div class="kitchen-subtitle">食材影像辨識與食譜推薦</div>
  </div>
</div>
<div class="kitchen-steps">
  <span><b>1</b>上傳食材照片</span><span>→</span>
  <span><b>2</b>AI 辨識與確認</span><span>→</span>
  <span><b>3</b>探索美味食譜</span>
</div>
""", unsafe_allow_html=True)

col_left, col_right = st.columns([1, 1.2], gap="large")

# --- 左欄：上傳照片與 AI 辨識 ---
with col_left:
    st.markdown('<div class="kitchen-section">1. 上傳食材照片</div>', unsafe_allow_html=True)
    uploaded_file = st.file_uploader(
        "支援 JPG / PNG 格式（建議單張照片包含一種主要食材）",
        type=["jpg", "jpeg", "png"]
    )

    if uploaded_file is not None:
        image_bytes = uploaded_file.getvalue()
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")

        # 轉成 Base64 直接內嵌顯示，徹底避開破圖問題
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        img_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
        st.markdown(
            f'<img src="data:image/png;base64,{img_b64}" style="width:100%; border-radius:8px; margin-bottom:8px;" />',
            unsafe_allow_html=True
        )
        st.caption("已上傳的食材照片")

        with st.spinner("AI 辨識中..."):
            predictions = predict_food(image, top_k=3)

        st.markdown("#### AI 預測 Top-3")
        for pred in predictions:
            ing_en = pred["Ingredient"]
            ing_zh = ZH_NAME_MAP.get(ing_en, ing_en)
            conf = pred["Confidence"]
            st.write(f"**Top {pred['Rank']}：{ing_zh} ({ing_en})** — {conf * 100:.2f}%")
            st.progress(min(max(conf, 0.0), 1.0))

        st.divider()
        st.markdown("#### 使用者確認食材")
        top3_names = [p["Ingredient"] for p in predictions]
        radio_options = top3_names + ["手動選擇其他食材"]

        choice = st.radio(
            "請確認辨識結果（若誤判可改選其他項目）：",
            options=radio_options,
            format_func=lambda x: f"{ZH_NAME_MAP[x]} ({x})" if x in ZH_NAME_MAP else x
        )

        if choice == "手動選擇其他食材":
            final_choice = st.selectbox(
                "從支援的 8 種食材中選擇：",
                options=class_names,
                format_func=lambda x: f"{ZH_NAME_MAP.get(x, x)} ({x})"
            )
        else:
            final_choice = choice

        if st.button("➕ 加入食材清單", type="primary", use_container_width=True):
            if final_choice not in st.session_state.ingredients_list:
                st.session_state.ingredients_list.append(final_choice)
                st.success(f"已加入：{ZH_NAME_MAP.get(final_choice, final_choice)}")
            else:
                st.info(f"{ZH_NAME_MAP.get(final_choice, final_choice)} 已經在清單中囉！")

# --- 右欄：已確認食材清單與食譜推薦 ---
with col_right:
    st.markdown(f'<div class="kitchen-section">2. 目前已確認食材 ({len(st.session_state.ingredients_list)} 種)</div>', unsafe_allow_html=True)

    if not st.session_state.ingredients_list:
        st.info("尚未加入任何食材。請從左側上傳照片並確認加入。")
    else:
        # 顯示已加入的食材與移除按鈕
        tag_cols = st.columns(4)
        for idx, item in enumerate(st.session_state.ingredients_list):
            with tag_cols[idx % 4]:
                if st.button(f"❌ {ZH_NAME_MAP.get(item, item)}", key=f"del_{item}", use_container_width=True):
                    st.session_state.ingredients_list.remove(item)
                    st.rerun()

        if st.button("🗑️ 清空全部食材"):
            st.session_state.ingredients_list = []
            st.rerun()

        st.divider()
        st.markdown('<div class="kitchen-section">3. 推薦料理（依食材吻合率排序）</div>', unsafe_allow_html=True)

        # 廚具篩選器（橫向單選切換）
        cook_filter = st.radio(
            "烹飪方式篩選：",
            options=["全部料理", "🍳 僅爐火／免烤箱", "🔥 烤箱料理"],
            horizontal=True
        )

        with st.spinner("正在向 TheMealDB 搜尋最佳食譜..."):
            all_recipes = search_and_rank_recipes(st.session_state.ingredients_list)

        # 依選擇套用篩選並取前 5 名
        if cook_filter == "🍳 僅爐火／免烤箱":
            recipes = [r for r in all_recipes if not r["needs_oven"]][:5]
        elif cook_filter == "🔥 烤箱料理":
            recipes = [r for r in all_recipes if r["needs_oven"]][:5]
        else:
            recipes = all_recipes[:5]

        if not recipes:
            st.warning("目前條件下查無對應食譜，請嘗試切換篩選條件或加入其他食材。")
        else:
            for r in recipes:
                with st.container(border=True):
                    r_col1, r_col2 = st.columns([1, 2])
                    with r_col1:
                        st.image(r["thumb"], use_container_width=True)
                    with r_col2:
                        st.markdown(f"### {r['name']}")
                        st.markdown(f"**烹飪方式**：{' · '.join(r['method_tags'])}")
                        st.markdown(f"**吻合率：{r['match_rate']:.1f}%**（已有 {len(r['matched'])} 種 / 還需準備 {r['missing_count']} 種）")
                        st.markdown(f"✅ **已有材料**：{', '.join(r['matched']) if r['matched'] else '無'}")
                        st.markdown(f"🛒 **還需準備**：{', '.join(r['missing']) if r['missing'] else '無'}")
                        if r["seasonings"]:
                            st.markdown(f"🧂 **基本調味料（不計入吻合率）**：{', '.join(r['seasonings'])}")

                        links = []
                        if r["youtube"]:
                            links.append(f"🎬 [YouTube 料理教學]({r['youtube']})")
                        if r["source"]:
                            links.append(f"🔗 [原始來源]({r['source']})")
                        if links:
                            st.markdown(" ｜ ".join(links))

                    with st.expander("查看完整材料份量與料理步驟"):
                        st.markdown("**完整材料：**")
                        st.write("、".join(r["full_ingredients"]))
                        st.markdown("**料理步驟：**")
                        st.write(r["instructions"])
