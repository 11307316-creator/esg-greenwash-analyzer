# 永續投資（ESG）漂綠偵測與新聞情緒分析儀 — Streamlit MVP

對應 2027 Coding101 初賽簡報的三大核心模組，支援「示範模式（免 API Key）」與「實測模式（上傳企業永續報告書 PDF + Google News RSS 抓取）」。

## 1. 快速啟動

```bash
pip install -r requirements.txt
streamlit run app.py
```

啟動後瀏覽器會自動開啟 `http://localhost:8501`。

## 2. 選配：串接 Gemini API

若要在「實測模式」啟用 AI 語意摘要與宣稱擷取，請先設定環境變數或直接貼在網頁左側欄：

```bash
export GEMINI_API_KEY="你的_API_KEY"
```

（若未填入 API Key，程式會自動切換為規則式分析，確保 Demo 不會中斷。）

## 3. 對應簡報的截圖與程式碼取材建議

- **Slide 11（三大功能模組截圖）**：分別切換 `模組一`、`模組二`、`模組三` 三個分頁截圖，直接替換原本的橘色佔位色塊。
- **Slide 14（核心設計理念與重點程式片段）**：可複製 `app.py` 裡的 `verify_citation()` 與 `greenwash_gap()` 兩個函式，拿掉原本的「樣本」標籤。
- **Slide 16（軟體協作說明）**：將這個資料夾推上 GitHub Repo，開 Feature Branch / Pull Request 後截圖。
- **Slide 18（AI 使用說明）**：記錄實際串接的模型（如 `gemini-2.5-flash`）與「示範模式刻意模擬幻覺引用被 `verify_citation()` 攔截」的驗證案例。
