"""
永續投資（ESG）漂綠偵測與新聞情緒分析儀 — Streamlit MVP
功能對應初賽簡報三大模組：
  1. 永續報告書漂綠快篩（PDF 逐頁解析與承諾擷取）
  2. 新聞情緒時間軸分析（Google News RSS + 情緒評分 + Plotly 時間軸）
  3. 原文頁碼錨點查證（Python 逐字核對防幻覺機制）
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# 選用套件：若本機未安裝仍可先開啟示範模式
try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    from google import genai
except ImportError:
    genai = None


# ---------------------------------------------------------------------------
# 頁面設定與基礎樣式
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="ESG 漂綠偵測與新聞情緒分析儀",
    page_icon="🌱",
    layout="wide",
)

st.markdown(
    """
    <style>
      .metric-card {
          background-color: #F4F6F8;
          border-left: 5px solid #2B70A8;
          padding: 14px 18px;
          border-radius: 6px;
          margin-bottom: 10px;
      }
      .badge-ok {
          background-color: #DCFCE7;
          color: #166534;
          padding: 2px 10px;
          border-radius: 999px;
          font-size: 0.85rem;
          font-weight: 600;
      }
      .badge-warn {
          background-color: #FEF3C7;
          color: #92400E;
          padding: 2px 10px;
          border-radius: 999px;
          font-size: 0.85rem;
          font-weight: 600;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# 核心工具函式（可直接放進簡報「重點程式片段」）
# ---------------------------------------------------------------------------
def normalize_text(text: str) -> str:
    """移除多餘空白與換行，降低 PDF 斷行導致的比對失敗。"""
    return re.sub(r"\s+", "", text or "")


def extract_pdf_pages(uploaded_file) -> dict[int, str]:
    """讀取永續報告書 PDF，建立 {頁碼: 當頁文字} 索引。"""
    if fitz is None:
        raise RuntimeError("尚未安裝 PyMuPDF，請執行：pip install pymupdf")
    pdf_bytes = uploaded_file.read()
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages_index: dict[int, str] = {}
    for i, page in enumerate(doc, start=1):
        pages_index[i] = page.get_text("text") or ""
    doc.close()
    return pages_index


def filter_esg_pages(
    pages_index: dict[int, str],
    keywords: tuple[str, ...] = ("淨零", "碳排", "溫室氣體", "再生能源", "減碳", "範圍三", "範疇三", "水資源", "工安", "裁罰", "勞資"),
    max_pages: int = 8,
) -> list[tuple[int, str]]:
    """依 ESG 關鍵字命中數挑選最相關頁面，避免把 200+ 頁全文直接丟給模型。"""
    scored: list[tuple[int, int, str]] = []
    for page_num, content in pages_index.items():
        hits = sum(content.count(kw) for kw in keywords)
        if hits > 0:
            scored.append((hits, page_num, content))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [(page_num, content) for _, page_num, content in scored[:max_pages]]


def verify_citation(claim: dict[str, Any], pages_index: dict[int, str]) -> dict[str, Any]:
    """
    核心防幻覺查證函式：
    檢查 AI 或規則引擎輸出的 quote 是否確實存在於對應 page 的 PDF 原文中。
    """
    page_num = int(claim.get("page", 0) or 0)
    quote = str(claim.get("quote", "")).strip()
    page_text = normalize_text(pages_index.get(page_num, ""))
    quote_norm = normalize_text(quote)

    if quote_norm and len(quote_norm) >= 6 and quote_norm in page_text:
        return {**claim, "verified": True, "flag": "已驗證（原文命中）"}
    return {**claim, "verified": False, "flag": "待人工查證"}


def greenwash_gap(claim_score_norm: float, news_sentiment_norm: float) -> float:
    """
    計算漂綠落差指標（Greenwash Gap）：
    - claim_score_norm: 報告書宣稱強度，範圍 0.0 ~ 1.0（愈高表示宣稱愈強）
    - news_sentiment_norm: 外部新聞情緒，範圍 0.0 ~ 1.0（將 -1~+1 轉換為 0~1）
    宣稱愈高、外部新聞愈負面，落差指標愈大（代表潛在漂綠風險愈高）。
    """
    return round(claim_score_norm - news_sentiment_norm, 2)


# ---------------------------------------------------------------------------
# 規則式備援分析（無 API Key 時也能直接跑通）
# ---------------------------------------------------------------------------
VAGUE_TERMS = ("致力於", "持續推動", "積極朝向", "努力達成", "友善環境", "永續願景", "未來將")
QUANT_PATTERN = re.compile(r"\d+(?:\.\d+)?\s*(?:%|萬噸|公噸|度|kWh|MWh|GWh|億元|年)")


def rule_based_claim_extraction(pages_index: dict[int, str]) -> list[dict[str, Any]]:
    """從最相關的 ESG 頁面擷取代表性宣稱段落，標記是否含模糊修辭或量化數字。"""
    top_pages = filter_esg_pages(pages_index, max_pages=6)
    claims: list[dict[str, Any]] = []

    for page_num, text in top_pages:
        sentences = [s.strip() for s in re.split(r"[。！？\n]+", text) if len(s.strip()) >= 18]
        for sent in sentences:
            has_esg = any(k in sent for k in ("淨零", "減碳", "再生能源", "碳排", "排放", "永續", "綠電", "工安"))
            if not has_esg:
                continue
            has_quant = bool(QUANT_PATTERN.search(sent))
            has_vague = any(v in sent for v in VAGUE_TERMS)
            category = "E-環境" if any(k in sent for k in ("碳", "綠電", "淨零", "能源", "排放")) else "S/G-社會治理"

            if has_quant and not has_vague:
                claim_score = 3.5
                note = "包含量化數據或明確年份，仍建議回查第三者確信範圍。"
            elif has_vague and not has_quant:
                claim_score = 4.6
                note = "出現模糊承諾用語，缺乏明確量化基準或時程。"
            else:
                claim_score = 4.0
                note = "提及永續目標，建議交叉核對資本支出與實際執行進度。"

            claims.append(
                {
                    "topic": f"{category} 聲明",
                    "summary": sent[:60] + ("…" if len(sent) > 60 else ""),
                    "claim_score": claim_score,
                    "has_quant": has_quant,
                    "has_vague": has_vague,
                    "page": page_num,
                    "quote": sent[:120],
                    "note": note,
                }
            )
            if len(claims) >= 6:
                return claims
    return claims


def ai_extract_claims_gemini(
    pages_index: dict[int, str],
    company_name: str,
    api_key: str,
) -> list[dict[str, Any]]:
    """使用 Gemini API（google-genai）分析篩選後的 ESG 頁面並輸出 JSON。"""
    if genai is None:
        raise RuntimeError("尚未安裝 google-genai，請執行：pip install google-genai")

    top_pages = filter_esg_pages(pages_index, max_pages=6)
    context_blocks = [f"【第 {p} 頁】\n{txt[:1800]}" for p, txt in top_pages]
    prompt = f"""
你是熟悉台灣《金融機構防漂綠參考指引》的永續投資分析師。
請檢視以下「{company_name}」永續報告書節錄頁面，找出 5 則最值得查證的 ESG 宣稱（包含可能過於模糊、缺乏基準年或量化證據的承諾）。

請**嚴格**以 JSON 陣列輸出，不要加 Markdown 註解。每個物件包含欄位：
- topic: 簡短主題（例如 "E-減碳目標"、"E-綠電使用"、"S-職場安全"）
- summary: 40 字內白話摘要
- claim_score: 宣稱強度 1.0~5.0（愈高表示口號愈強烈）
- has_quant: true/false（是否含明確量化數據或基準年）
- has_vague: true/false（是否含模糊公關修辭）
- page: 來源頁碼（整數，必須來自下方提供的【第 N 頁】）
- quote: 逐字抄自該頁原文的片段（15~80 字，不可改寫，以便 Python 自動查證）
- note: 25 字內查證重點建議

節錄內容：
{chr(10).join(context_blocks)}
""".strip()

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    raw = (response.text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE)
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("AI 回傳格式非 JSON 陣列")
    return data


# ---------------------------------------------------------------------------
# 新聞擷取與情緒分析（Google News RSS + 關鍵字備援）
# ---------------------------------------------------------------------------
POS_WORDS = ("獲獎", "肯定", "創高", "綠電", "減碳有成", "領先", "認證", "再生能源", "淨零", "突破")
NEG_WORDS = ("裁罰", "開罰", "罰鍰", "污染", "汙染", "工安", "意外", "勞資", "爭議", "漂綠", "超標", "事故", "違法")


def fetch_google_news_rss(company_name: str, max_items: int = 12) -> list[dict[str, Any]]:
    """透過 Google News RSS 抓取企業相關 ESG／環保／爭議新聞。"""
    if feedparser is None:
        raise RuntimeError("尚未安裝 feedparser，請執行：pip install feedparser")

    query = f"{company_name} (ESG OR 永續 OR 環保 OR 減碳 OR 裁罰 OR 工安)"
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    feed = feedparser.parse(url)

    items: list[dict[str, Any]] = []
    for entry in feed.entries[:max_items]:
        published = getattr(entry, "published_parsed", None)
        date_str = datetime(*published[:3]).strftime("%Y-%m-%d") if published else datetime.now().strftime("%Y-%m-%d")
        title = str(getattr(entry, "title", "")).strip()
        link = str(getattr(entry, "link", "")).strip()
        items.append({"date": date_str, "title": title, "link": link})
    return items


def score_news_sentiment_rule(items: list[dict[str, Any]]) -> pd.DataFrame:
    """規則式情緒評分（-1.0 ~ +1.0），方便離線測試或與 LLM 結果交叉比對。"""
    rows = []
    for it in items:
        t = it["title"]
        pos = sum(1 for w in POS_WORDS if w in t)
        neg = sum(1 for w in NEG_WORDS if w in t)
        score = max(-1.0, min(1.0, (pos - neg) * 0.45))
        label = "正面" if score > 0.1 else ("負面" if score < -0.1 else "中立")
        category = (
            "E-環境"
            if any(k in t for k in ("環保", "減碳", "污染", "汙染", "綠電", "碳排", "再生能源"))
            else ("S-社會" if any(k in t for k in ("工安", "意外", "勞資", "事故")) else "G-治理/綜合")
        )
        rows.append({**it, "sentiment": round(score, 2), "label": label, "category": category})
    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date")
    return df


def build_demo_data() -> tuple[dict[int, str], list[dict[str, Any]], pd.DataFrame]:
    """內建示範資料：免 API Key、免上傳即可展示三大模組畫面。"""
    demo_pages = {
        42: "本公司致力於推動環境永續，未來將持續朝向淨零排放目標邁進，積極營造友善環境的營運模式。",
        68: "2025 年範疇一與範疇二溫室氣體排放量較基準年 2020 年下降 14.2%，並完成 ISO 14064-1 第三方查證。",
        115: "本公司積極擴大綠色採購與供應鏈減碳，鼓勵合作夥伴共同實踐永續願景。",
        149: "2025 年全廠區再生能源使用率達 18.5%，預計 2030 年提升至 40%。",
    }
    demo_claims = [
        {
            "topic": "E-淨零承諾",
            "summary": "宣稱致力於推動淨零排放，但未揭露基準年與階段減量百分比。",
            "claim_score": 4.7,
            "has_quant": False,
            "has_vague": True,
            "page": 42,
            "quote": "本公司致力於推動環境永續，未來將持續朝向淨零排放目標邁進",
            "note": "屬模糊願景修辭，建議補充量化減碳路徑。",
        },
        {
            "topic": "E-碳排揭露",
            "summary": "範疇一與二較 2020 基準年下降 14.2%，具第三方查證。",
            "claim_score": 3.4,
            "has_quant": True,
            "has_vague": False,
            "page": 68,
            "quote": "2025 年範疇一與範疇二溫室氣體排放量較基準年 2020 年下降 14.2%",
            "note": "含基準年與明確數值，可再追蹤範疇三揭露。",
        },
        {
            "topic": "G-供應鏈管理",
            "summary": "宣稱鼓勵供應鏈減碳，但無揭露具體稽核比例或淘汰機制。",
            "claim_score": 4.3,
            "has_quant": False,
            "has_vague": True,
            "page": 115,
            "quote": "鼓勵合作夥伴共同實踐永續願景",
            "note": "建議確認是否有實際評核家數與金額。",
        },
        {
            "topic": "E-模型幻覺攔截示範",
            "summary": "（刻意模擬 AI 幻覺引用）宣稱 2025 年綠電占比達 100%。",
            "claim_score": 5.0,
            "has_quant": True,
            "has_vague": False,
            "page": 149,
            "quote": "本公司已於 2025 年達成 100% 再生能源供電",
            "note": "原文實際為 18.5%，系統成功攔截錯誤引用！",
        },
    ]
    demo_news = pd.DataFrame(
        [
            {"date": "2026-07-12", "title": "示範企業發布年度永續報告書 宣示淨零目標", "link": "https://example.com/1", "sentiment": 0.45, "label": "正面", "category": "E-環境"},
            {"date": "2026-08-05", "title": "示範企業獲選 ESG 永續評鑑前段班", "link": "https://example.com/2", "sentiment": 0.65, "label": "正面", "category": "G-治理/綜合"},
            {"date": "2026-09-18", "title": "示範企業工廠廢水排放超標 遭主管機關裁罰", "link": "https://example.com/3", "sentiment": -0.85, "label": "負面", "category": "E-環境"},
            {"date": "2026-10-10", "title": "示範企業廠區傳出工安意外 相關單位調查中", "link": "https://example.com/4", "sentiment": -0.75, "label": "負面", "category": "S-社會"},
            {"date": "2026-11-02", "title": "示範企業宣布檢討設備並擴大綠電採購", "link": "https://example.com/5", "sentiment": 0.25, "label": "正面", "category": "E-環境"},
            {"date": "2026-12-01", "title": "外資評析示範企業漂綠爭議與轉型進度", "link": "https://example.com/6", "sentiment": -0.40, "label": "負面", "category": "G-治理/綜合"},
        ]
    )
    demo_news["date"] = pd.to_datetime(demo_news["date"])
    return demo_pages, demo_claims, demo_news


# ---------------------------------------------------------------------------
# 側邊欄控制項
# ---------------------------------------------------------------------------
st.sidebar.title("⚙️ 分析設定")
mode = st.sidebar.radio(
    "執行模式",
    ["示範模式（免 API Key）", "實測模式（上傳 PDF + 抓取新聞）"],
    index=0,
)
company_name = st.sidebar.text_input("企業名稱（用於新聞查詢）", value="示範企業")
gemini_api_key = st.sidebar.text_input(
    "Gemini API Key（選填）",
    value=os.getenv("GEMINI_API_KEY", ""),
    type="password",
    help="留白時會自動改用內建規則式分析，確保 Demo 不中斷。",
)
uploaded_pdf = None
if mode == "實測模式（上傳 PDF + 抓取新聞）":
    uploaded_pdf = st.sidebar.file_uploader("上傳企業永續報告書（PDF）", type=["pdf"])

st.sidebar.markdown("---")
st.sidebar.caption("※ 本工具僅供資訊查證與競賽展示，不構成任何投資建議。")


# ---------------------------------------------------------------------------
# 主畫面標題與資料載入
# ---------------------------------------------------------------------------
st.title("🌱 永續投資（ESG）漂綠偵測與新聞情緒分析儀")
st.caption("結合財金專業指標、Python 量化查證與 AI 語意理解 — 讓 200+ 頁永續報告書「看得懂、查得到、信得過」")

if mode == "示範模式（免 API Key）":
    pages_index, raw_claims, news_df = build_demo_data()
    st.info("目前為**示範模式**：內建 1 則刻意模擬的 AI 幻覺引用，展示系統如何在第 149 頁自動攔截錯誤來源。")
else:
    if uploaded_pdf is None:
        st.warning("請先在左側上傳企業永續報告書 PDF，或先切換回「示範模式」瀏覽畫面。")
        st.stop()

    with st.spinner("正在解析 PDF 並建立頁碼索引…"):
        pages_index = extract_pdf_pages(uploaded_pdf)
    st.success(f"PDF 解析完成，共讀取 {len(pages_index)} 頁。")

    with st.spinner("正在擷取報告書 ESG 宣稱…"):
        if gemini_api_key.strip():
            try:
                raw_claims = ai_extract_claims_gemini(pages_index, company_name, gemini_api_key.strip())
            except Exception as exc:
                st.warning(f"Gemini 分析失敗（{exc}），已自動切換為規則式擷取。")
                raw_claims = rule_based_claim_extraction(pages_index)
        else:
            raw_claims = rule_based_claim_extraction(pages_index)

    with st.spinner("正在抓取近期 Google News RSS 並分析情緒…"):
        try:
            rss_items = fetch_google_news_rss(company_name, max_items=12)
            news_df = score_news_sentiment_rule(rss_items)
        except Exception as exc:
            st.warning(f"新聞抓取失敗（{exc}），目前僅顯示報告書分析。")
            news_df = pd.DataFrame()

# 執行核心 Python 原文查證
verified_claims = [verify_citation(c, pages_index) for c in raw_claims]

# 計算核心量化指標
avg_claim = sum(float(c.get("claim_score", 3.0)) for c in verified_claims) / len(verified_claims) if verified_claims else 0.0
avg_claim_norm = avg_claim / 5.0
avg_sent = float(news_df["sentiment"].mean()) if not news_df.empty else 0.0
avg_sent_norm = (avg_sent + 1.0) / 2.0
gap = greenwash_gap(avg_claim_norm, avg_sent_norm)
verified_count = sum(1 for c in verified_claims if c["verified"])

if gap >= 0.35:
    risk_text, risk_color = "高漂綠風險", "#D9467A"
elif gap >= 0.15:
    risk_text, risk_color = "中度落差（需留意）", "#D97706"
else:
    risk_text, risk_color = "低落差（言行較一致）", "#15803D"

# 頂部 KPI 卡片
k1, k2, k3, k4 = st.columns(4)
k1.metric("報告書宣稱強度", f"{avg_claim:.2f} / 5.00")
k2.metric("外部新聞平均情緒", f"{avg_sent:+.2f}", help="範圍 -1.0（極負面）至 +1.0（極正面）")
k3.metric("漂綠落差指標 (Gap)", f"{gap:+.2f}", risk_text)
k4.metric("原文錨點驗證率", f"{verified_count} / {len(verified_claims)}")

st.markdown("---")

# 三大分頁（完全對應簡報 Slide 11 三大功能模組）
tab1, tab2, tab3 = st.tabs(
    ["📄 模組一：永續報告書漂綠快篩", "📰 模組二：新聞情緒時間軸分析", "🔎 模組三：原文頁碼錨點查證"]
)

with tab1:
    st.subheader("永續報告書漂綠快篩總覽")
    left, right = st.columns([1.3, 1])

    with left:
        summary_rows = [
            {
                "主題": c.get("topic", ""),
                "宣稱強度": float(c.get("claim_score", 0)),
                "含模糊修辭": "是" if c.get("has_vague") else "否",
                "含明確量化": "是" if c.get("has_quant") else "否",
                "頁碼": c.get("page", ""),
                "查證狀態": c.get("flag", ""),
            }
            for c in verified_claims
        ]
        st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)

    with right:
        fig_gap = go.Figure(
            data=[
                go.Bar(
                    x=["報告書宣稱強度\n(0~1)", "外部新聞情緒\n(0~1)"],
                    y=[round(avg_claim_norm, 2), round(avg_sent_norm, 2)],
                    marker_color=["#2B70A8", "#FFC400"],
                    text=[f"{avg_claim_norm:.2f}", f"{avg_sent_norm:.2f}"],
                    textposition="outside",
                )
            ]
        )
        fig_gap.update_layout(
            title=f"言行落差比較（Gap = {gap:+.2f}｜{risk_text}）",
            yaxis_range=[0, 1.15],
            height=300,
            margin=dict(t=50, b=20, l=20, r=20),
        )
        st.plotly_chart(fig_gap, use_container_width=True)

with tab2:
    st.subheader("新聞情緒時間軸分析")
    if news_df.empty:
        st.info("目前尚未取得新聞資料，請確認公司名稱或網路連線。")
    else:
        c1, c2 = st.columns([1.5, 1])
        with c1:
            fig_line = px.line(
                news_df,
                x="date",
                y="sentiment",
                markers=True,
                color_discrete_sequence=["#2B70A8"],
                title=f"{company_name} ESG 新聞情緒走勢",
                labels={"date": "日期", "sentiment": "情緒分數 (-1 ~ +1)"},
                hover_data=["title", "category", "label"],
            )
            fig_line.add_hline(y=0, line_dash="dash", line_color="#94A3B8")
            fig_line.update_yaxes(range=[-1.1, 1.1])
            st.plotly_chart(fig_line, use_container_width=True)

        with c2:
            dist = news_df["label"].value_counts().reset_index()
            dist.columns = ["情緒", "則數"]
            fig_pie = px.pie(
                dist,
                names="情緒",
                values="則數",
                color="情緒",
                color_discrete_map={"正面": "#16A34A", "中立": "#94A3B8", "負面": "#D9467A"},
                title="正／中／負面新聞分布",
            )
            st.plotly_chart(fig_pie, use_container_width=True)

        st.markdown("#### 近期新聞清單")
        display_news = news_df.copy()
        display_news["date"] = display_news["date"].dt.strftime("%Y-%m-%d")
        st.dataframe(
            display_news[["date", "category", "label", "sentiment", "title", "link"]],
            use_container_width=True,
            hide_index=True,
            column_config={"link": st.column_config.LinkColumn("新聞連結")},
        )

with tab3:
    st.subheader("原文頁碼錨點查證（防幻覺核對）")
    st.caption("每項結論皆由 Python 自動比對 PDF 對應頁碼之原文；未命中原文者一律標記為「待人工查證」。")

    for idx, c in enumerate(verified_claims, start=1):
        badge = (
            f"<span class='badge-ok'>✓ {c['flag']}</span>"
            if c["verified"]
            else f"<span class='badge-warn'>⚠ {c['flag']}</span>"
        )
        with st.expander(f"#{idx} {c.get('topic', '')}｜P.{c.get('page', '-')}｜{c.get('summary', '')}", expanded=(not c["verified"])):
            st.markdown(f"**查證狀態：** {badge}", unsafe_allow_html=True)
            st.markdown(f"**引述原文（AI／規則擷取）：**\n> {c.get('quote', '')}")
            st.markdown(f"**分析備註：** {c.get('note', '')}")
            actual_page_text = pages_index.get(int(c.get("page", 0) or 0), "")
            if actual_page_text:
                with st.container(border=True):
                    st.caption(f"PDF 第 {c.get('page')} 頁原文節錄：")
                    st.write(actual_page_text[:450] + ("…" if len(actual_page_text) > 450 else ""))