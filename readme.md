# 永續投資（ESG）漂綠偵測與新聞情緒分析儀

2027 Coding101 參賽作品。專為一般散戶投資人設計的 ESG 資訊查證工具，將動輒超過 200 頁的企業永續報告書轉化為易讀的風險摘要，並結合外部新聞情緒與原文頁碼錨點驗證，協助投資人「看得懂、查得到、信得過」。

## 專案簡介

台灣 ESG 基金與 ETF 規模龐大，但一般投資人難以逐頁比對長篇永續報告書與外部輿論；若直接以通用 AI 提問，則容易遇到引用錯亂或幻覺問題。

本專案採用「**企業內部宣稱（報告書）× 外部輿論現實（新聞情緒）**」雙軌交叉比對架構，並實作 Python 原文頁碼錨點驗證機制：

- **示範模式（免 API Key）**：內建完整模擬案例，開啟即可體驗三大模組與防幻覺攔截效果。
- **實測模式**：支援上傳企業永續報告書 PDF（200+ 頁），並即時抓取公開 ESG 新聞進行分析。若未填入 Gemini API Key，系統會自動切換為規則式分析，確保操作不中斷。

## 三大核心模組

1. **永續報告書漂綠快篩**
   - 自動擷取 ESG 關鍵宣稱，標記模糊承諾、缺乏明確量化基準或選擇性揭露段落。
   - 計算「言行落差指標（Greenwash Gap）」：將報告書宣稱強度（0～1）減去外部新聞情緒（-1～+1 轉換為 0～1），以 `≥ 0.35`（高風險）、`0.15～0.34`（中度落差）、`< 0.15`（低落差）分級提示。
2. **新聞情緒時間軸分析**
   - 透過 Google News RSS（`feedparser`）即時彙整企業 ESG 相關新聞。
   - 依時間軸視覺化呈現正面、中立與負面情緒變化，協助辨識重大爭議事件。
3. **原文頁碼錨點查證**
   - 每項分析結論皆綁定報告書頁碼與原文片段。
   - 透過 `verify_citation()` 比對引述內容是否確實存在於對應頁碼，未命中原文者一律標記為「**待人工查證**」。

## 系統架構

| 層級 | 說明 | 使用技術 |
| :--- | :--- | :--- |
| 資料輸入層 | 永續報告書 PDF 上傳與公開新聞擷取 | PyMuPDF、Google News RSS (`feedparser`) |
| 解析與 AI 語意層 | PDF 切塊保留頁碼、語意摘要與宣稱擷取 | Gemini 2.5 Flash API（選配） |
| Python 量化與查證層 | 漂綠落差計算與原文防幻覺驗證 | Python、`verify_citation()`、`greenwash_gap()` |
| 視覺化呈現層 | 互動式儀表板與情緒走勢圖 | Streamlit、Plotly、Pandas（部署於 Streamlit Community Cloud） |

## 安裝與啟動方式

### 1. 取得專案並安裝套件

```bash
git clone [https://github.com/11307316-creator/esg-greenwash-analyzer.git](https://github.com/11307316-creator/esg-greenwash-analyzer.git)
cd esg-greenwash-analyzer
pip install -r requirements.txt

streamlit run app.py

export GEMINI_API_KEY="你的_API_KEY"
